import json
import sys
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from factory.api import app_for
from factory.cli import main
from factory.display_time import PACIFIC, readable, stamp, time_zone
from factory.observability import export
from factory.store import Store


@pytest.fixture
def cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FACTORY_HOME", str(tmp_path))

    def invoke(*args):
        monkeypatch.setattr(sys, "argv", ["factory", *args])
        main()
        return json.loads(capsys.readouterr().out)

    return invoke


@pytest.mark.parametrize(
    "instant, expected",
    [
        ("2026-03-08T09:59:59Z", "2026-03-08 01:59:59 PST (UTC-08:00)"),
        ("2026-03-08T10:00:00Z", "2026-03-08 03:00:00 PDT (UTC-07:00)"),
        ("2026-11-01T08:30:00Z", "2026-11-01 01:30:00 PDT (UTC-07:00)"),
        ("2026-11-01T09:30:00Z", "2026-11-01 01:30:00 PST (UTC-08:00)"),
    ],
)
def test_pacific_transitions(instant, expected):
    assert stamp(instant, time_zone("PST")) == expected
    assert stamp(datetime.fromisoformat(instant).timestamp(), time_zone(PACIFIC)) == expected


def test_cli_invite_and_audit_dates_without_altering_deadlines(cli):
    assert cli("timezone") == {"timezone": PACIFIC}
    admin = cli("login")
    visitor = cli("guest", "invite", "Alex", "--hours", "2")
    raw = cli("--raw-timestamps", "guest", "list")[0]
    guest = cli("guest", "list")[0]
    log = cli("logs")
    assert [e["kind"] for e in log] == ["operator login issued", "invited"]
    assert admin["code"] not in str(log) and visitor["code"] not in str(log)
    for key in ("redeem_until", "expires"):
        assert admin[key] == log[0]["detail"][key]
        assert visitor[key] == guest[key] == log[1]["detail"][key]
        assert guest[key] == stamp(raw[key], time_zone(PACIFIC))
    assert raw["expires"] - raw["redeem_until"] == 6300
    assert cli("timezone", "Asia/Kathmandu")["timezone"] == "Asia/Kathmandu"
    assert cli("guest", "list")[0]["expires"].endswith("(UTC+05:45)")
    assert cli("--raw-timestamps", "guest", "list")[0] == raw
    assert cli("logs")[0]["ts"].endswith("(UTC+05:45)")
    assert cli("timezone", "PST") == {"timezone": PACIFIC}


def test_legacy_event_and_scanner_dates_are_formatted_on_read():
    data = {
        "detail": '{"expires":0}',
        "kind": "invited",
        "scans": {"trivy_db": "2026-07-09T03:04:05.12345678Z"},
        "active_ms": 1234,
    }
    shown = readable(data, time_zone(PACIFIC))
    assert shown["detail"]["expires"] == "1969-12-31 16:00:00 PST (UTC-08:00)"
    assert shown["scans"]["trivy_db"] == "2026-07-08 20:04:05 PDT (UTC-07:00)"
    assert shown["active_ms"] == 1234 and data["detail"] == '{"expires":0}'
    assert readable({"trivy_db": True}, time_zone("UTC"))["trivy_db"] is True


def test_old_and_new_operator_events_can_be_read_together(cli, tmp_path):
    store = Store(tmp_path)
    legacy = ["abcdef0123456789abcdef01", "123456789012345678901234", "{invalid"]
    with store.tx() as sql:
        for detail in legacy:
            store.event(sql, "operator", "invited", detail)
    ticket = cli("login")
    entries = cli("logs")
    assert [row["detail"] for row in entries[:-1]] == legacy
    assert entries[-1]["detail"]["expires"] == ticket["expires"]


def test_run_logs_memory_and_grafana_follow_preference(cli, tmp_path):
    run = cli("build", "--model", "fixture")
    rid = run["id"]
    cli("approve", rid, run["revision"])
    cli("remember", rid, run["revision"])
    later = cli("build", "Schedule nightly exports", "--model", "fixture")
    assert later["memory"][0]["expires"] == cli("memory")[0]["expires"]
    raw = cli("--raw-timestamps", "status", rid)
    assert type(raw["history"][0]["ts"]) is int
    cli("timezone", "UTC")
    assert cli("status")[0]["updated"].endswith("UTC (UTC+00:00)")
    events = cli("logs", rid)
    assert events == cli("status", rid)["history"]
    assert all(e["ts"].endswith("UTC (UTC+00:00)") for e in events)
    assert raw == cli("--raw-timestamps", "status", rid)
    assert cli("memory")[0]["expires"].endswith("UTC (UTC+00:00)")
    export(Store(tmp_path), tmp_path / "snapshot")
    board = json.loads((tmp_path / "snapshot/boards/workflow.json").read_text(encoding="utf8"))
    panel = board["panels"][0]
    assert "UTC (UTC+00:00)" in panel["title"]
    assert events[0]["ts"] in panel["targets"][0]["csvContent"]


def test_only_operator_can_update_shared_preference(tmp_path, cli):
    store = Store(tmp_path)
    path = "/api/timezone"

    def login(name, is_owner):
        invite = store.invite(name, operator=is_owner)
        return client.post("/api/session", json={"name": name, "code": invite["code"]}).json()

    with TestClient(
        app_for(store), base_url="http://127.0.0.1", headers={"X-Factory": "local"}
    ) as client:
        assert client.get(path).status_code == 401
        visitor = login("Visitor", False)
        assert "timezone" not in visitor
        assert client.get(path).status_code == 403
        assert client.post(path, json={"timezone": "UTC"}).status_code == 403
        assert client.post(path + "/preview", json={}).status_code == 403
        store.revoke(visitor["id"])
        assert client.get(path).status_code == 401
        assert client.post(path, json={"timezone": "UTC"}).status_code == 401
        assert client.post(path + "/preview", json={}).status_code == 401
        assert store.zone().key == PACIFIC
        assert login("Owner", True)["timezone"] == PACIFIC
        assert PACIFIC in client.get(path).json()["choices"]
        for bad in ("../GMT", "Outside/Missing", "   "):
            assert client.post(path, json={"timezone": bad}).status_code == 409
        assert cli("timezone") == {"timezone": PACIFIC}
        changed = client.post(path, json={"timezone": "America/New_York"})
        assert changed.json() == cli("timezone") == {"timezone": "America/New_York"}
        assert client.get("/api/session").json()["timezone"] == "America/New_York"
        assert isinstance(client.get("/api/guests").json()[0]["expires"], int)
        cli("timezone", "UTC")
        assert client.get(path).json()["timezone"] == "UTC"
        assert store.history("operator")[-1]["kind"] == "time zone changed"


def test_console_display_labels_use_server_time_zone(cli, tmp_path):
    store = Store(tmp_path)
    ticket = store.invite("owner", operator=True)
    with TestClient(
        app_for(store), base_url="http://127.0.0.1", headers={"X-Factory": "local"}
    ) as client:
        client.post("/api/session", json={"name": ticket["name"], "code": ticket["code"]})
        zone = "America/Havana"
        preview = client.post("/api/timezone/preview", json={"timezone": zone}).json()
        assert preview["display"] == stamp(preview["at"], time_zone(zone))
        assert store.zone().key == PACIFIC
        cli("timezone", zone)
        future = client.post("/api/timezone/preview", json={"hours": 2}).json()
        guest = client.post(
            "/api/guests", json={"name": "Alex", "hours": 2, "expires": future["at"]}
        ).json()
        assert guest["expires_display"] == future["display"]
        row = cli("guest", "list")[0]
        for key in ("expires", "redeem_until"):
            assert type(guest[key]) is int
            assert row[key] == guest[key + "_display"]
        rid = cli("build", "--model", "fixture")["id"]
        assert client.get("/api/runs").json()[0]["updated_display"] == cli("status")[0]["updated"]
        history = client.get("/api/runs/" + rid).json()["history"]
        assert history[0]["ts_display"] == cli("logs", rid)[0]["ts"]
        assert type(history[0]["ts"]) is int
