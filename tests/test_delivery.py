"""Synthetic review, Git and delivery exercises. No production credentials or network."""

import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from factory import (
    agents,
    delivery,
    delivery_config,
    deployments,
    gates,
    repository,
    sandbox,
    workspace,
)
from factory.cli import parser
from factory.cli import run as cli
from factory.delivery import Decision, Delivery
from factory.flow import Factory
from factory.store import Conflict, Limits, Store, fingerprint


def synthetic_checks(monkeypatch):
    monkeypatch.setattr(
        gates,
        "scan",
        lambda code: {"checkov": True, "trivy": True, "code_digest": fingerprint(code)},
    )
    monkeypatch.setattr(
        gates, "current", lambda code, scans: scans.get("code_digest") == fingerprint(code)
    )
    monkeypatch.setattr(
        sandbox,
        "verify",
        lambda code: {"passed": 'row["tenant"]' in code and 'row["status"]' in code},
    )
    monkeypatch.setattr(gates, "authorize", lambda decision: all(decision.values()))
    monkeypatch.setattr(delivery_config, "authorize", lambda *_: None)


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    store = Store(tmp_path_factory.mktemp("review"))
    with pytest.MonkeyPatch.context() as patch:
        synthetic_checks(patch)
        return store.root, prepare_run(store)


def prepare_run(store):
    factory = Factory(store)
    rid = factory.submit(agents.Request(model="fixture"))["id"]
    for phase in ("spec", "plan"):
        result = factory.work(rid)
        assert result["phase"] == phase
        factory.approve(rid, result["revision"])
    assert factory.work(rid)["phase"] == "fixture_verified"
    return rid


@pytest.fixture
def candidate(store, monkeypatch, template):
    # Clone the quiescent fixture. Every test owns its SQLite ledger, refs and files.
    folder, rid = template
    shutil.copytree(folder, store.root, dirs_exist_ok=True)
    synthetic_checks(monkeypatch)
    return rid


def request(service, rid, action, reason=""):
    view = service.view(rid)
    return Decision(action=action, revision=view["actions"][action], reason=reason)


def apply(service, rid, *actions):
    for action in actions:
        run = service.decide(rid, request(service, rid, action))
    return run


def test_review_repair_promotion_restart_and_lesson(store, candidate, monkeypatch):
    rid = candidate
    service = Delivery(store)
    before = store.get(rid)
    old = request(service, rid, "approve")
    reason = "Evaluate status first for this synthetic report"
    called = []
    invoke = agents.invoke

    def capture(s, r, role, context):
        called.append((role, context))
        return invoke(s, r, role, context)

    monkeypatch.setattr(agents, "invoke", capture)
    changed = service.decide(rid, request(service, rid, "changes", reason))
    assert called[0][1]["review_feedback"] == {"reason": reason, "first": "complete"}
    assert [name for name, _ in called] == ["engineer", "platform", "qa", "reviewer"]
    assert changed["phase"] == "fixture_verified"
    assert changed["code"] == sandbox.selector(["complete", "tenant"])
    assert changed["git"]["head"] != before["git"]["head"]
    assert changed["repairs"] == 1
    with pytest.raises(Conflict, match="Stale"):
        service.decide(rid, old)
    opened = apply(service, rid, "approve")
    assert opened["phase"] == "pr_open"
    pr = opened["delivery"]["pr"]
    mirror = repository.verify_export(store, pr, changed["code"])
    assert repository.git(mirror, "ls-tree", "--name-only", pr["head"]).splitlines() == [
        b"demo.yaml",
        b"export_service.py",
        b"selector.py",
    ]
    with pytest.raises(Conflict):
        service.decide(rid, Decision(action="prod", revision=old.revision))
    assert not store.recall("documents")
    apply(service, rid, "merge", "dev")
    restarted = Delivery(Store(store.root))
    delivered = apply(restarted, rid, "stage", "prod")
    receipts = delivered["delivery"]["receipts"]
    assert [item["stage"] for item in receipts] == ["dev", "stage", "prod"]
    assert {r["artifact"] for r in receipts} == {delivered["delivery"]["artifact"]}
    assert not store.recall("documents")
    saved = apply(restarted, rid, "lesson")
    lesson = store.recall("documents")[0]
    assert not store.recall("other") and lesson["source"] == rid
    assert not restarted.view(rid)["actions"]
    store.retire(saved["delivery"]["lesson"])
    assert not store.recall("documents")
    assert (
        workspace._git(workspace.folder_for(store, saved), "rev-parse", "main")
        == before["git"]["base"]
    )
    assert not repository.git(mirror, "remote")


def test_api_privileges_race_and_rejection(store, candidate, client, sign_in):
    path = f"/api/runs/{candidate}/delivery"
    choice = request(Delivery(store), candidate, "reject", "do not deliver")
    assert store.configure(1, Limits(repairs=0), preview=True)["affected_runs"] == [candidate]
    assert client.get(path).status_code == 401
    sign_in(store.invite("guest"))
    assert client.get(path).status_code == 403
    assert client.post(path, json=choice.model_dump()).status_code == 403
    owner = store.invite("owner", operator=True)
    sign_in(owner)
    assert client.get(path).json()["actions"]["reject"] == choice.revision
    assert client.post(path, json={**choice.model_dump(), "target": "prod"}).status_code == 422
    assert client.post(path, json={**choice.model_dump(), "reason": " "}).status_code == 409
    assert client.post(path, json=choice.model_dump()).json()["phase"] == "rejected"
    assert client.post(path, json=choice.model_dump()).status_code == 409
    assert store.history(candidate)[-1]["actor"] == owner["id"]
    assert store.get(candidate)["proof"]["passed"]
    assert store.configure(1, Limits(repairs=0), preview=True)["affected_runs"] == []
    rejected = store.get(candidate)["delivery"]["decisions"][-1]
    assert (
        rejected["source"]["path"] == "selector.py"
        and rejected["destinations"]["stage"]["account"] == "stage"
    )
    store.revoke(owner["id"])
    assert client.post(path, json=choice.model_dump()).status_code == 401


def test_concurrent_decision_is_consumed_once(store, candidate):
    service = Delivery(store)
    choice = request(service, candidate, "approve")

    def decide(_):
        try:
            return service.decide(candidate, choice)["phase"]
        except Conflict:
            return "blocked"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(decide, range(2))) == ["blocked", "pr_open"]
    assert len(store.get(candidate)["delivery"]["decisions"]) == 1


def test_resume_after_local_ref_update_via_cli(store, candidate, monkeypatch):
    def command(*args):
        return cli(parser().parse_args(["delivery", candidate, *args]), Store(store.root))

    stage = repository.Repository.stage

    def interrupt_stage(*args, **kwargs):
        stage(*args, **kwargs)
        raise OSError("Lost staging acknowledgement")

    with monkeypatch.context() as patch:
        patch.setattr(repository.Repository, "stage", interrupt_stage)
        with pytest.raises(Conflict, match="incomplete"):
            command("approve", command()["actions"]["approve"])
    assert command()["reconcile"]
    assert len(list((store.root / "exports").glob("*.git"))) == 1
    command("approve", command()["actions"]["approve"])
    assert len(list((store.root / "exports").glob("*.git"))) == 1
    original = command()["actions"]["merge"]
    merge = repository.merge_local

    deadline = command()["expires"]
    with monkeypatch.context() as patch:

        def stale_scan(*args, **kwargs):
            patch.setattr(gates, "current", lambda *_: False)
            merge(*args, **kwargs)

        patch.setattr(repository, "merge_local", stale_scan)
        with pytest.raises(Conflict, match="Verification expired"):
            command("merge", original)
    original = command()["actions"]["merge"]
    with monkeypatch.context() as patch:

        def slow_preflight(*args, **kwargs):
            patch.setattr(delivery, "time", SimpleNamespace(time=lambda: deadline))
            merge(*args, **kwargs)

        patch.setattr(repository, "merge_local", slow_preflight)
        with pytest.raises(Conflict, match="expired"):
            command("merge", original)
    run = store.get(candidate)
    repository.verify_export(store, run["delivery"]["pr"], run["code"])
    original = command()["actions"]["merge"]

    def interrupt(*args, **kwargs):
        merge(*args, **kwargs)
        raise OSError("Lost local merge acknowledgement")

    with monkeypatch.context() as patch:
        patch.setattr(repository, "merge_local", interrupt)
        with pytest.raises(Conflict, match="incomplete"):
            command("merge", original)
    assert command()["reconcile"]
    with pytest.raises(Conflict, match="Stale"):
        command("merge", original)
    result = command("merge", command()["actions"]["merge"])
    assert result["phase"] == "merged"
    pr = result["delivery"]["pr"]
    assert pr["head"] == pr["merged"]
    assert "pending" not in result["delivery"]
    assert len(result["delivery"]["decisions"]) == 6
    assert {d["policy"] for d in result["delivery"]["decisions"]} == {delivery_config.policy_id()}


def test_stale_decisions_and_repair_limit(store, candidate, monkeypatch):
    d = Delivery(store)
    choice = request(d, candidate, "approve")
    store.configure(1, Limits(repairs=0))
    with pytest.raises(Conflict, match="Repair limit"):
        d.decide(candidate, request(d, candidate, "changes", "reverse the conditions"))
    with monkeypatch.context() as patch:
        patch.setattr(gates, "current", lambda *_: False)
        with pytest.raises(Conflict, match="expired"):
            d.decide(candidate, choice)
    with monkeypatch.context() as patch:
        patch.setattr(delivery_config, "policy_id", lambda: "changed")
        with pytest.raises(Conflict, match="Stale"):
            d.decide(candidate, choice)
    folder = workspace.folder_for(store, store.get(candidate))
    (folder / "selector.py").write_text("changed")
    with pytest.raises(Conflict):
        d.decide(candidate, choice)
    assert "delivery" not in store.get(candidate)


def test_mapped_checkout_drift_and_unrelated_files(store, candidate):
    app = store.root / "existing"
    (app / "app").mkdir(parents=True)
    (app / "app" / "selector.py").write_bytes(workspace.seed()["selector.py"].encode())
    (app / "other").write_text("preserve")
    workspace._git(app, "init", "--initial-branch=main")
    workspace._git(app, "add", ".")
    workspace._git(app, "commit", "-m", "application")
    (app / "other").write_text("uncommitted")
    path = store.root / "delivery.json"
    path.write_text(
        json.dumps(
            {"documents": {"application": {"path": str(app), "selector": "app/selector.py"}}}
        )
    )
    d = Delivery(store)
    mapped = json.loads(path.read_text())
    mapped["documents"]["github"] = {"app": "sample", "repository": "demo/app", "repository_id": 42}
    path.write_text(json.dumps(mapped))
    assert set(d.view(candidate)["actions"]) == {"changes", "reject"}
    del mapped["documents"]["github"]
    path.write_text(json.dumps(mapped))
    run = apply(d, candidate, "approve")
    pr = run["delivery"]["pr"]
    folder = repository.verify_export(store, pr, run["code"])
    assert repository.git(folder, "show", pr["head"] + ":other") == b"preserve"
    assert (app / "other").read_text() == "uncommitted"
    merge = request(d, candidate, "merge")
    workspace._git(app, "commit", "-am", "different base")
    with pytest.raises(Conflict, match="source"):
        d.decide(candidate, merge)
    assert store.get(candidate)["phase"] == "pr_open"
    assert not workspace._git(app, "branch", "--list", "factory/*")


@pytest.mark.parametrize("interruption", ["before_restore", "final_read"])
def test_failed_health_rolls_back_and_stops(store, candidate, monkeypatch, interruption):
    d = Delivery(store)
    apply(d, candidate, "approve", "merge", "dev")
    prior = {**workspace.seed(), "selector.py": sandbox.selector(["complete", "tenant"])}
    old = {
        "files": prior,
        "artifact": fingerprint(prior),
        "operation": "original",
    }
    with store.tx() as sql:
        p = deployments.Local(sql, "documents", "stage")
        p.install(p.read(), old, "original")
    probe = deployments.Local.healthy
    monkeypatch.setattr(
        deployments.Local,
        "healthy",
        lambda self, slot: (
            probe(self, slot) and (self.key != "documents/stage" or slot.release == old)
        ),
    )
    install = deployments.Local.install

    def stop_before_restore(self, expected, desired, operation):
        if operation.endswith("-rollback"):
            raise OSError("Simulated interruption before rollback")
        return install(self, expected, desired, operation)

    # Model an external write that committed with no acknowledgement. Simulate its receipt
    # in a second transaction since the SQLite simulator itself shares the run transaction.
    with monkeypatch.context() as patch:

        def stop_after_intent(*args):
            raise OSError("Simulated timeout")

        patch.setattr(d, "_finish", stop_after_intent)
        with pytest.raises(Conflict, match="incomplete"):
            apply(d, candidate, "stage")
    pending = store.get(candidate)["delivery"]["pending"]
    with store.tx() as sql:
        stage = deployments.Local(sql, "documents", "stage")
        stage.install(stage.read(), pending["release"], pending["revision"])
    monkeypatch.setattr(gates, "current", lambda *_: False)
    with monkeypatch.context() as patch:
        patch.setattr(deployments.Local, "healthy", probe)
        with pytest.raises(Conflict, match="blocked promotion"):
            apply(d, candidate, "stage")
    held = store.get(candidate)
    assert held["phase"] == "dev_healthy"
    assert held["delivery"]["pending"]["observation"]["operation"] == pending["revision"]
    assert set(d.view(candidate)["actions"]) == {"stage"}
    with monkeypatch.context() as patch:
        if interruption == "before_restore":
            patch.setattr(deployments.Local, "install", stop_before_restore)
            error = "incomplete"
        else:
            health = deployments.Local.healthy

            def lost_read(provider):
                raise OSError("Lost final read after restoration")

            def fail_final_read_after_restore_health(self, slot):
                result = health(self, slot)
                if slot.operation.endswith("-rollback"):
                    patch.setattr(deployments, "inspect_slot", lost_read)
                return result

            patch.setattr(deployments.Local, "healthy", fail_final_read_after_restore_health)
            error = "blocked promotion"
        with pytest.raises(Conflict, match=error):
            apply(d, candidate, "stage")
    if interruption == "final_read":
        assert store.history(candidate)[-1]["kind"] == "restoration observed, promotion held"
        assert store.get(candidate)["delivery"]["pending"]["observation"]["operation"].endswith(
            "-rollback"
        )
    assert store.get(candidate)["delivery"]["pending"]["failed"]
    monkeypatch.setattr(deployments.Local, "healthy", probe)
    result = apply(Delivery(Store(store.root)), candidate, "stage")
    assert result["phase"] == "rolled_back"
    assert set(d.view(candidate)["actions"]) == {"lesson"}
    with store.tx() as sql:
        assert deployments.Local(sql, "documents", "stage").read().release == old
        assert not deployments.Local(sql, "documents", "prod").read().release
    assert not store.recall("documents")
    apply(d, candidate, "lesson")
    assert "rollback" in Store(store.root).recall("documents")[0]["rule"]
