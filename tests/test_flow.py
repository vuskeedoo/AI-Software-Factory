from concurrent.futures import ThreadPoolExecutor

import pytest

from factory import agents, gates, sandbox, workspace
from factory.flow import Factory
from factory.store import Conflict, Limits, Store, fingerprint


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path)


def start(f, **extra):
    return f.work(f.submit(agents.Request(model="fixture", **extra))["id"])


def accept(f, run):
    f.approve(run["id"], run["revision"])
    return f.work(run["id"])


@pytest.fixture
def checks(monkeypatch):
    def scan(code):
        return {"trivy": True, "checkov": True, "code_digest": fingerprint(code)}

    def proof(code):
        return {"passed": 'tenant"]' in code and "status" in code}

    monkeypatch.setattr(gates, "scan", scan)
    monkeypatch.setattr(
        gates, "current", lambda code, evidence: evidence.get("code_digest") == fingerprint(code)
    )
    monkeypatch.setattr(sandbox, "verify", proof)
    monkeypatch.setattr(gates, "authorize", lambda args: all(args.values()))


def test_handoffs_resume_without_using_old_authority(store, checks):
    f = Factory(store)
    spec = start(f)
    assert not (store.root / "runs" / spec["id"] / ".git").exists()
    with pytest.raises(Conflict):
        store.remember(spec["id"], spec["revision"])
    plan = accept(f, spec)
    with pytest.raises(Conflict):
        f.approve(spec["id"], spec["revision"])
    store.remember(spec["id"], spec["revision"])
    restarted = Factory(Store(store.root))
    result = accept(restarted, plan)
    assert result["phase"] == "fixture_verified"
    assert result["policy"] and not result["negative"]["passed"]
    assert len(result["roles"]) == 6
    assert "tenant" in result["git"]["patch"]
    assert not store.recall("external")
    later = start(restarted, request="Schedule a document export.")
    assert later["memory"][0]["source"] == spec["id"]
    assert not later["approvals"] and not later["compatible"]
    later = accept(restarted, later)
    with pytest.raises(Conflict):
        restarted.approve(later["id"], later["revision"])


def test_memory_retired_while_waiting(store):
    f = Factory(store)
    spec = start(f)
    accept(f, spec)
    uid = store.remember(spec["id"], spec["revision"])
    later = start(f)
    store.retire(uid)
    with pytest.raises(Conflict, match="retired"):
        f.approve(later["id"], later["revision"])
    assert store.recall("documents") == []


def test_approval_rejects_different_target_or_file(store):
    f = Factory(store)
    spec = start(f)
    with pytest.raises(Conflict):
        f.approve(spec["id"], "a" * 64)
    next(store.root.rglob("spec.md")).write_text("overwritten", encoding="utf8")
    with pytest.raises(Conflict, match="no longer"):
        f.approve(spec["id"], spec["revision"])


def test_scan_failure_holds_gate(store, checks, monkeypatch):
    f = Factory(store)
    plan = accept(f, start(f))
    monkeypatch.setattr(gates, "authorize", lambda _: False)
    paused = accept(f, plan)
    assert paused["phase"] == "paused" and paused["next"] == "scan"
    assert not paused["policy"]
    path = store.root / "runs" / paused["id"] / "selector.py"
    path.write_text("tampered", encoding="utf8")
    assert "revision" in f.work(paused["id"])["error"]


def test_missing_isolation_does_not_run_on_host(store, checks, monkeypatch):
    f = Factory(store)
    plan = accept(f, start(f))

    def missing(_):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(sandbox, "verify", missing)
    candidate = accept(f, plan)
    assert candidate["phase"] == "paused" and candidate["next"] == "negative"
    assert "proof" not in candidate and "policy" not in candidate


def test_regression_repaired_in_same_branch(store, checks, monkeypatch):
    f = Factory(store)
    plan = accept(f, start(f))
    normal = agents.fixture
    attempts = iter([["tenant"], ["tenant", "complete"]])

    def faulty(role, ctx):
        if role == "engineer":
            return agents.Patch(filters=next(attempts), summary="test candidate")
        return normal(role, ctx)

    monkeypatch.setattr(agents, "fixture", faulty)
    final = accept(f, plan)
    assert final["phase"] == "fixture_verified" and final["repairs"] == 1


def test_unavailable_model_pauses_without_fallback(store, monkeypatch):
    def offline(*args, **kwargs):
        raise agents.httpx.ConnectError("offline")

    monkeypatch.setattr(agents.httpx.Client, "post", offline)
    f = Factory(store)
    result = f.work(f.submit(agents.Request())["id"])
    assert result["phase"] == "paused"
    assert result["model"] == "qwen3:4b" and result["documents"] == {}
    assert store.tokens(result["id"]) == 4096


def test_recovered_lease_cannot_commit_stale_checkpoint(store):
    run = Factory(store).submit(agents.Request(model="fixture"))
    _, old = store.claim(run["id"])
    with pytest.raises(Conflict):
        store.claim(run["id"])
    with store.tx() as sql:
        sql("UPDATE runs SET until=0")
    assert Factory(Store(store.root)).work(run["id"])["phase"] == "spec"
    with pytest.raises(Conflict):
        store.checkpoint(run, old, "stale")


def test_reserve_budget_once_under_contention(store):
    store.configure(1, Limits(project_tokens_daily=4096))
    run = {"id": "request", "project": "a"}

    def spend(i):
        try:
            reservation = store.reserve(run, 4096)
        except Conflict:
            return False
        store.settle(reservation, 4096)
        return True

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sum(pool.map(spend, range(3))) == 1
    assert Store(store.root).tokens("request") == 4096
    with pytest.raises(Conflict):
        store.configure(1, Limits())
    with pytest.raises(ValueError):
        Limits(external_usd=1)


def test_no_freeform_python_in_guest():
    with pytest.raises(ValueError):
        sandbox.selector(["custom"])
    with pytest.raises(ValueError):
        sandbox.verify("print('not a selector')")


def test_opa_missing_or_invalid(monkeypatch):
    monkeypatch.setattr(gates, "_json", lambda cmd, cwd: ({}, 0))
    assert not gates.authorize({})
    monkeypatch.setattr(
        gates, "_json", lambda cmd, cwd: ({"result": [{"expressions": [{"value": "true"}]}]}, 0)
    )
    assert not gates.authorize({})


def test_promote_verifies_dependencies_and_current_files(store):
    f = Factory(store)
    source = start(f)
    accept(f, source)
    uid = store.remember(source["id"], source["revision"])
    dependent = start(f)
    accept(f, dependent)
    store.retire(uid)
    with pytest.raises(Conflict, match="retired"):
        store.remember(dependent["id"], dependent["revision"])
    another = start(f)
    accept(f, another)
    next((store.root / "runs" / another["id"]).rglob("spec.md")).write_text("edit", encoding="utf8")
    with pytest.raises(Conflict, match="no longer"):
        store.remember(another["id"], another["revision"])


def test_validity_does_not_depend_on_retrieval_limit(store):
    f = Factory(store)
    source = start(f)
    accept(f, source)
    uid = store.remember(source["id"], source["revision"])
    later = start(f)
    with store.tx() as sql:
        for i in range(11):
            sql(
                "INSERT INTO decisions SELECT ?,project,source,revision,rule,active,expires FROM decisions WHERE id=?",
                (str(i), uid),
            )
    assert uid not in {r["id"] for r in store.recall("documents")}
    assert f.approve(later["id"], later["revision"])["phase"] == "planning"


@pytest.mark.parametrize("point", ["init", "commit"])
def test_git_interruption_reconciles_without_new_proposal(store, checks, monkeypatch, point):
    f = Factory(store)
    plan = accept(f, start(f))
    original = workspace._git

    def interrupted(folder, *args):
        output = original(folder, *args)
        if args[0] == point and (point == "init" or "Apply reviewed export request" in args):
            raise OSError("lost acknowledgement")
        return output

    monkeypatch.setattr(workspace, "_git", interrupted)
    paused = accept(f, plan)
    assert paused["phase"] == "paused" and paused["next"] == "commit"
    monkeypatch.setattr(workspace, "_git", original)
    done = Factory(Store(store.root)).work(plan["id"])
    assert done["phase"] == "fixture_verified", done.get("error")
    assert sum(r["role"] == "engineer" for r in done["roles"]) == 1
    assert "spec.md" in done["git"]["patch"]


@pytest.mark.parametrize("edit", ["file", "index", "selector"])
def test_preserve_unreviewed_changes(store, checks, monkeypatch, edit):
    f = Factory(store)
    plan = accept(f, start(f))
    monkeypatch.setattr(gates, "authorize", lambda x: False)
    run = accept(f, plan)
    folder = workspace.folder_for(store, run)
    path = folder / ("selector.py" if edit == "selector" else "docs/extra.md")
    path.write_text("operator change", encoding="ascii")
    if edit == "index":
        workspace._git(folder, "add", "--", "docs/extra.md")
    run["proposal"] = sandbox.selector(["complete"])
    with pytest.raises(Conflict):
        workspace.feature(store, run)
    assert path.read_text() == "operator change"
    assert workspace._git(folder, "rev-parse", "HEAD") == run["git"]["head"]


def test_expiry_during_review_invalidates_proof(store, checks, monkeypatch):
    f = Factory(store)
    plan = accept(f, start(f))
    check = gates.current

    def expire(_):
        monkeypatch.setattr(gates, "current", lambda *args: False)
        return True

    monkeypatch.setattr(gates, "authorize", expire)
    paused = accept(f, plan)
    assert paused["phase"] == "paused" and paused["next"] == "scan"
    assert not {"negative", "proof", "scans", "policy"}.intersection(paused)
    monkeypatch.setattr(gates, "current", check)
    monkeypatch.setattr(gates, "authorize", lambda _: True)
    assert f.work(plan["id"])["phase"] == "fixture_verified"


def test_final_budget_check_prevents_late_completion(store, checks, monkeypatch):
    f = Factory(store)
    plan = accept(f, start(f))

    def reduced(_):
        store.configure(1, Limits(run_tokens=0))
        return True

    monkeypatch.setattr(gates, "authorize", reduced)
    paused = accept(f, plan)
    assert (
        paused["phase"] == "paused" and "run_tokens" in paused["error"] and not paused.get("policy")
    )


def test_uncertain_timeout_and_durable_queue(store):
    from factory.budget import Busy

    f = Factory(store)
    a, b = (f.submit(agents.Request(model="fixture")) for _ in range(2))
    store.configure(1, Limits(workers=1))
    first, lease = store.claim(a["id"])
    assert f.work(b["id"])["phase"] == "waiting"
    store.checkpoint(first, lease, "interrupted", finished=True)
    hold = store.reserve(a, 4096)
    store.settle(hold, None)
    with pytest.raises(Busy):
        store.reserve(b, 4096)
    assert not store.waiting()
    with store.tx() as sql:
        sql("UPDATE usage SET busy_until=0")
    assert Factory(Store(store.root)).work(store.waiting())["phase"] == "spec"
    assert store.tokens(a["id"]) == 4096


def test_scoped_limits_and_revert(store):
    run = Factory(store).submit(agents.Request())
    scope = "documents/build"
    preview = store.configure(1, Limits(run_tokens=5000), scope, preview=True)
    assert preview["affected_runs"] == [run["id"]]
    store.configure(1, Limits(run_tokens=5000), scope, "Local exercise")
    assert store.allowance(run, "qa")["remaining"]["run_tokens"] == 5000
    with pytest.raises(Conflict, match="inherited"):
        store.configure(2, Limits(run_tokens=6000), scope + "/qa")
    store.configure(2, Limits(**store.config(1, scope)["limits"]), scope, "Restore baseline")
    assert store.allowance(run, "qa")["limits"]["run_tokens"] == 96000
    assert "Restore baseline" in store.history("operator")[-1]["detail"]


def test_probe_rejects_a_visible_host_marker(tmp_path):
    from factory.assets.probe import check_marker

    marker = tmp_path / "host-only.txt"
    marker.write_text("probe")
    with pytest.raises(RuntimeError, match="invalid host mapping"):
        check_marker(marker)


@pytest.mark.parametrize(
    "result",
    [
        None,
        [],
        {},
        [1],
        ["bad"],
        [{"Target": "requirements.txt", "Class": "lang-pkgs", "Type": "pip", "Packages": []}],
        "missing",
    ],
)
def test_incomplete_scanner_report_blocks_review(monkeypatch, result):
    report = {
        "SchemaVersion": 2,
        "ArtifactName": ".",
        "ArtifactType": "filesystem",
        "Trivy": {"Version": "test"},
    }
    if result != "missing":
        report["Results"] = result
    monkeypatch.setattr(gates, "environment", lambda code: "test")
    monkeypatch.setattr(gates, "database", lambda cache: "test")
    monkeypatch.setattr(gates, "_json", lambda cmd, cwd: (report, 0))
    evidence = gates.scan("fixed input")
    assert (
        not evidence["trivy"]
        and not evidence["checkov"]
        and not gates.current("fixed input", evidence)
    )


def test_revision_supersedes_the_original_without_inheriting_approval(store):
    f = Factory(store)
    plan = accept(f, start(f))
    revised = f.revise(plan["id"], plan["revision"], "Schedule the report nightly.")
    assert store.get(plan["id"])["phase"] == "superseded"
    with pytest.raises(Conflict):
        f.approve(plan["id"], plan["revision"])
    with pytest.raises(Conflict):
        store.remember(plan["id"], plan["approvals"]["spec"])
    draft = f.work(revised["id"])
    assert not draft["approvals"] and draft["phase"] == "spec" and not draft["compatible"]
    assert "nightly" in draft["documents"]["intent"]
