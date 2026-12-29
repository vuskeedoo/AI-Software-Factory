"""Guest checks in the disposable Windows machine only."""

import ctypes
import os
import runpy
import sys
from pathlib import Path


def check_marker(marker):
    if marker.exists():
        raise RuntimeError("invalid host mapping")


if __name__ == "__main__":
    size = ctypes.c_ulong()
    status = ctypes.windll.iphlpapi.GetAdaptersInfo(None, ctypes.byref(size))
    if status != 232:  # ERROR_NO_DATA
        raise RuntimeError(f"network adapter present or unknown ({status})")
    check_marker(Path(Path(r"C:\payload\host-marker.path").read_text(encoding="utf8")))
    try:
        Path(r"C:\payload\unexpected.txt").write_text("probe", encoding="ascii")
    except PermissionError:
        pass
    else:
        raise RuntimeError("payload is writable")
    os.chdir(r"C:\out")
    worker = [sys.executable, "-I", "-B", r"C:\payload\verify_export.py", "interrupt"]
    if os.spawnv(os.P_WAIT, sys.executable, worker) != 17:
        raise RuntimeError("interruption checkpoint failed")
    runpy.run_module("verify_export", run_name="__main__")
