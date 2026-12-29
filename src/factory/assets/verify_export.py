"""Trusted acceptance harness. Run only inside a disposable sandbox."""

import json
import os
import sys
import time
import tracemalloc
from pathlib import Path

from export_service import Exports, Identity
from selector import select


def expect(kind, fn, *args):
    try:
        fn(*args)
    except kind as error:
        return error.args
    raise AssertionError("expected failure")


def check():
    a, b = Identity("A", "1"), Identity("B", "2")
    now = [0]
    service = Exports(
        [
            {"id": "A-001", "tenant": "A", "status": "complete"},
            {"id": "A-002", "tenant": "A", "status": "pending"},
            {"id": "B-001", "tenant": "B", "status": "complete"},
        ],
        lambda: now[0],
        select,
        r"C:\factory-worker.db",
    )
    service.allowed.update({a, b})
    job = service.request(a, "key")
    if sys.argv[-1] == "interrupt":
        assert service.status(a, job) == "queued"
        service.publish(job)
        os._exit(17)  # committed, but the worker never acknowledges delivery
    assert service.status(a, job) == "ready"
    service.publish(job)
    service.publish(job)
    assert service.db.execute("SELECT count(*), count(content) FROM jobs").fetchone() == (1, 1)
    assert list(
        service.db.execute("SELECT retry FROM attempts WHERE job=? ORDER BY rowid", (job,))
    ) == [(0,), (1,), (1,)]
    assert service.download(a, job).splitlines() == ["id,status", "A-001,complete"]
    for read in (service.status, service.download):
        assert expect(KeyError, read, b, job) == expect(KeyError, read, b, -1)
        service.allowed.remove(a)
        expect(PermissionError, read, a, job)
        service.allowed.add(a)
    assert job == service.request(a, "key")
    expect(ValueError, service.request, a, "key", "different")
    now[0] = 900
    expect(KeyError, service.download, a, job)
    service.cleanup()
    service.publish(service.request(a, "key"))
    expect(KeyError, service.status, a, job)
    expect(KeyError, service.download, a, job)
    assert service.db.execute("SELECT count(content) FROM jobs").fetchone() == (0,)
    service.rows = [{"id": str(i), "tenant": "A", "status": "complete"} for i in range(10000)]
    batch = service.request(a, "big")
    service.publish(batch)
    assert len(service.download(a, batch).splitlines()) == 10001
    service.rows.append(service.rows[-1])
    overflow = service.request(a, "overflow")
    assert expect(ValueError, service.publish, overflow) == ("10,000 row limit",)
    expect(KeyError, service.download, a, overflow)
    service.db.close()


if __name__ == "__main__":
    start = time.perf_counter()
    tracemalloc.start()
    try:
        check()
        passed = True
    except AssertionError:
        passed = False
    report = {
        "passed": passed,
        "ms": round(1000 * (time.perf_counter() - start)),
        "peak_bytes": tracemalloc.get_traced_memory()[1],
    }
    Path("result.json").write_text(json.dumps(report), encoding="ascii")
