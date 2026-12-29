"""Export sanitized, point-in-time Grafana dashboards. No prompts, passwords or private paths."""

import csv
import io
import json
import time
from pathlib import Path

DATASOURCE = {"type": "grafana-testdata-datasource", "uid": "factory-snapshot"}


def panel(uid, title, rows):
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerows(rows)
    return {
        "type": "table",
        "id": uid,
        "title": title,
        "datasource": DATASOURCE,
        "gridPos": {"x": 0, "y": (uid - 1) * 9, "w": 24, "h": 9},
        "targets": [
            {
                "refId": "A",
                "scenarioId": "csv_content",
                "csvContent": buffer.getvalue(),
                "datasource": DATASOURCE,
            }
        ],
        "fieldConfig": {"defaults": {}, "overrides": []},
        "options": {"showHeader": True, "cellHeight": "sm"},
    }


def export(store, destination):
    root = Path(destination).resolve()
    boards = root / "boards"
    for folder in (boards, root / "provisioning/dashboards", root / "provisioning/datasources"):
        folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    rows = [["Run", "State", "Model", "Tokens", "Attempts", "Active ms"]]
    traces = [["Run", "Event", "UTC"]]
    timings = [["Run", "Role", "Duration ms", "Model"]]
    for summary in store.recent():
        rid = summary["id"]
        r = store.get(rid)
        rows.append(
            [rid[:10], r["phase"], r["model"], store.tokens(rid), r["repairs"], r["active_ms"]]
        )
        for event in store.history(rid):
            traces.append(
                [rid[:10], event["kind"], time.strftime("%H:%M:%S", time.gmtime(event["ts"]))]
            )
        for item in r["roles"]:
            timings.append([rid[:10], item["role"], item["ms"], r["model"]])
    for uid, title, table in (
        ("operations", "Factory operations", rows),
        ("workflow", "Workflow explorer", traces),
        ("agents", "Agent performance", timings),
    ):
        data = {
            "title": title,
            "uid": "asf-" + uid,
            "schemaVersion": 39,
            "editable": False,
            "tags": ["software-factory", "local-snapshot"],
            "panels": [panel(1, "Local snapshot · " + stamp, table)],
        }
        (boards / f"{uid}.json").write_text(json.dumps(data), encoding="utf8")
    ds = {
        "apiVersion": 1,
        "datasources": [
            {
                "name": "Factory snapshot",
                "uid": DATASOURCE["uid"],
                "type": DATASOURCE["type"],
                "access": "proxy",
                "editable": False,
            }
        ],
    }
    provider = {
        "apiVersion": 1,
        "providers": [
            {
                "name": "AI Software Factory",
                "folder": "AI Software Factory",
                "type": "file",
                "disableDeletion": True,
                "updateIntervalSeconds": 15,
                "options": {"path": str(boards)},
            }
        ],
    }
    for directory, doc in [("datasources", ds), ("dashboards", provider)]:
        (root / "provisioning" / directory / "factory.yaml").write_text(
            json.dumps(doc), encoding="utf8"
        )
    return str(root)
