"""Trusted acceptance harness. Run only inside a disposable sandbox."""

import json
import time
import tracemalloc
from pathlib import Path

from export_service import Exports, Identity
from selector import select


def expect(kind, fn, *args):
    try:
        fn(*args)
    except kind:
        return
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
    )
    service.allowed.update({a, b})
    job = service.request(a, "key")
    service.publish(job)
    assert service.download(a, job).splitlines() == ["id,status", "A-001,complete"]
    expect(KeyError, service.download, b, job)
    expect(KeyError, service.download, b, (b, "missing"))
    service.allowed.remove(a)
    expect(PermissionError, service.download, a, job)
    service.allowed.add(a)
    assert job == service.request(a, "key")
    expect(ValueError, service.request, a, "key", "different")
    service.publish(job)
    service.publish(job)
    assert len(service.files) == 1 and len(service.attempts) == 3
    now[0] = 900
    expect(KeyError, service.download, a, job)
    service.cleanup()
    assert not service.files
    service.rows = [{"id": str(i), "tenant": "A", "status": "complete"} for i in range(10000)]
    batch = service.request(a, "big")
    service.publish(batch)
    assert len(service.download(a, batch).splitlines()) == 10001
    service.rows.append(service.rows[-1])
    overflow = service.request(a, "overflow")
    expect(ValueError, service.publish, overflow)
    assert overflow not in service.files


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
