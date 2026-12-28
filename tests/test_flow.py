from concurrent.futures import ThreadPoolExecutor

import pytest

from factory import agents, gates, sandbox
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
    assert candidate["phase"] == "paused" and candidate["next"] == "qa"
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
