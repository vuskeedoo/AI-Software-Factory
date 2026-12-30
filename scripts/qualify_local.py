"""Opt-in synthetic drill. Uses local Ollama and Windows Sandbox. Never touches operator runs."""

import json
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

from factory import agents, workspace
from factory.display_time import readable
from factory.flow import Factory
from factory.store import Store


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def drill(root):
    start = time.monotonic()
    original = Store(root / "synthetic")
    factory = Factory(original)
    rid = factory.submit(agents.Request())["id"]
    for expected in ("spec", "plan", "review_ready"):
        result = factory.work(rid)
        print(result["phase"], original.tokens(rid), flush=True)
        require(result["phase"] == expected, result.get("error", "Unexpected phase"))
        if expected in ("spec", "plan"):
            # Test-only approvals cover the built-in example inside the disposable store.
            require(
                result["compatible"] and result["request"] == agents.DEFAULT_REQUEST, "Wrong sample"
            )
            factory.approve(rid, result["revision"])
            if expected == "spec":
                original.remember(rid, result["revision"])
    require({x["role"] for x in result["roles"]} == set(agents.ROLES), "Missing role")
    require(
        result["policy"] and result["proof"]["passed"] and not result["negative"]["passed"],
        "Missing proof",
    )
    evidence = {k: result[k] for k in ("negative", "proof", "scans", "policy")}
    print(json.dumps(readable(evidence, original.zone())), flush=True)

    # Restore a quiescent synthetic snapshot on a new path, then start a different session.
    recovery_start = time.monotonic()
    restore = root / "restored"
    restore.mkdir()
    with (
        closing(sqlite3.connect(original.root / "factory.db")) as src,
        closing(sqlite3.connect(restore / "factory.db")) as dest,
    ):
        src.backup(dest)
        require(dest.execute("PRAGMA integrity_check").fetchone() == ("ok",), "Restore failed")
    shutil.copytree(original.root / "runs", restore / "runs")
    recovered = Store(restore)
    workspace.check_candidate(recovered, recovered.get(rid))
    require(original.history(rid) == recovered.history(rid), "Incomplete history")
    require(original.tokens(rid) == recovered.tokens(rid), "Lost usage")
    print("Local restore verified in %.2fs" % (time.monotonic() - recovery_start), flush=True)
    factory = Factory(recovered)
    other = factory.submit(agents.Request(request="Schedule a nightly export of completed jobs."))
    later = factory.work(other["id"])
    require(later["phase"] == "spec" and not later["compatible"], "Scheduling must stop")
    require(
        [m["source"] for m in later["memory"]] == [rid] and not later["approvals"], "Unsafe recall"
    )
    require(not recovered.recall("another"), "Cross-project recall")
    print("Recalled one source with no approval. Total %.2fs" % (time.monotonic() - start))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="factory-drill-") as location:
        drill(Path(location))
