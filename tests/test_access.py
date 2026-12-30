import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from factory.api import app_for
from factory.observability import export
from factory.store import Conflict, Store


@pytest.fixture
def pair(tmp_path):
    store = Store(tmp_path)
    with TestClient(
        app_for(store), base_url="http://127.0.0.1", headers={"X-Factory": "local"}
    ) as client:
        yield store, client


def sign(client, invite):
    return client.post("/api/session", json={k: invite[k] for k in ("name", "code")})


def test_guest_cannot_access_operator_state(pair):
    store, client = pair
    assert client.get("/api/runs").status_code == 401
    ticket = store.invite("operator")
    assert sign(client, ticket).json()["role"] == "guest"
    assert sign(client, ticket).status_code == 409
    assert client.get("/api/replay").status_code == 200
    for path in ("runs", "guests", "limits", "memory/documents"):
        assert client.get("/api/" + path).status_code == 403
    assert client.post("/api/runs", json={}).status_code == 403
    assert client.post("/api/guests", json={"name": "test"}).status_code == 403
    other = store.redeem("other", store.invite("other")["code"])
    store.revoke(ticket["id"])
    assert client.get("/api/replay").status_code == 401
    assert store.principal(other)["role"] == "guest"


def test_guest_code_race_and_wrong_identity(pair):
    store, _ = pair
    ticket = store.invite("reviewer")
    with pytest.raises(Conflict):
        store.redeem("different", ticket["code"])

    def attempt(i):
        try:
            return bool(store.redeem("reviewer", ticket["code"]))
        except Conflict:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(attempt, range(2))) == 1
    assert ticket["code"] not in str(store.visitors()) + str(store.history("operator"))


def test_expiration(pair):
    store, client = pair
    ticket = store.invite("guest")
    with store.tx() as sql:
        sql("UPDATE guests SET redeem_until=0")
    assert sign(client, ticket).status_code == 409
    assert sign(client, store.invite("guest2")).status_code == 200
    with store.tx() as sql:
        sql("UPDATE guests SET expires=0")
    assert client.get("/api/session").status_code == 401


def test_console_and_api_model_choices(pair):
    store, client = pair
    sign(client, store.invite("operator", operator=True))
    catalog = client.get("/api/catalog").json()
    assert catalog["default_model"] == "qwen3:8b"
    assert {"qwen3:8b", "qwen3:4b", "fixture"} <= set(catalog["models"])
    assert client.post("/api/runs", json={}).json()["model"] == catalog["default_model"]
    selected = client.post("/api/runs", json={"model": "qwen3:4b"}).json()
    assert selected["model"] == "qwen3:4b"
    assert client.post("/api/runs", json={"model": "unknown"}).status_code == 422


def test_owner_workflow_and_export(pair, tmp_path):
    store, client = pair
    assert client.get("/", headers={"host": "unrelated.invalid"}).status_code == 400
    assert (
        client.post("/api/runs", headers={"Origin": "https://example.invalid"}, json={}).status_code
        == 403
    )
    sign(client, store.invite("operator", operator=True))
    work = client.post(
        "/api/runs", json={"model": "fixture", "request": "Export private label 7384"}
    ).json()
    path = "/api/runs/" + work["id"]
    spec = client.post(path + "/work", json={}).json()
    assert spec["phase"] == "spec"
    result = client.post(path + "/approve", json={"revision": spec["revision"]})
    assert result.status_code == 200
    assert client.post(path + "/approve", json={"revision": spec["revision"]}).status_code == 409
    assert client.post(path + "/work", json={}).json()["phase"] == "plan"
    assert client.get(path).json()["tokens"] == 0
    target = tmp_path / "grafana"
    export(store, target)
    boards = list((target / "boards").glob("*.json"))
    assert len(boards) == 3
    for board in boards:
        payload = board.read_text(encoding="utf8")
        assert "private label" not in payload and work["id"] not in payload
        assert json.loads(payload)["panels"][0]["targets"][0]["csvContent"]
    client.post("/api/logout", json={})
    assert client.get(path).status_code == 401


def test_audit_has_attribution_without_secrets(pair):
    store, client = pair
    operator = store.invite("owner", operator=True)
    sign(client, operator)
    rid = client.post("/api/runs", json={"model": "fixture"}).json()["id"]
    path = f"/api/runs/{rid}"
    revision = client.post(path + "/work", json={}).json()["revision"]
    client.post(path + "/approve", json={"revision": revision})
    assert store.history(rid)[-1]["actor"] == operator["id"]
    import time

    end = int(time.time()) + 3595
    visitor = client.post("/api/guests", json={"name": "guest", "hours": 1, "expires": end}).json()
    assert visitor["expires"] == end
    assert sign(client, visitor).status_code == 200
    assert client.post(path + "/approve", json={"revision": revision}).status_code == 403
    events = store.history("operator")
    assert events[-2]["kind"] == "redeemed" and events[-2]["detail"] == visitor["id"]
    assert events[-1]["actor"] == visitor["id"] and "403 approve" in events[-1]["detail"]
    assert visitor["code"] not in str(events) and operator["code"] not in str(events)


def test_redemption_expires_while_waiting_for_database(pair, monkeypatch):
    import time
    from contextlib import contextmanager

    store, _ = pair
    ticket = store.invite("Guest")
    original = store.tx

    @contextmanager
    def delayed():
        with original() as sql:
            monkeypatch.setattr(time, "time", lambda: ticket["redeem_until"])
            yield sql

    monkeypatch.setattr(store, "tx", delayed)
    with pytest.raises(Conflict, match="expired"):
        store.redeem(ticket["name"], ticket["code"])
    assert not store.visitors()[0]["enrolled"]
