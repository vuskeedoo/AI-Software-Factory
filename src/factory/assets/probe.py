"""Guest checks in the disposable Windows machine only."""

import ctypes
import os
import runpy
from pathlib import Path

if __name__ == "__main__":
    size = ctypes.c_ulong()
    status = ctypes.windll.iphlpapi.GetAdaptersInfo(None, ctypes.byref(size))
    if status != 232:  # ERROR_NO_DATA
        raise RuntimeError(f"network adapter present or unknown ({status})")
    if Path(r"C:\host-only.txt").exists():
        raise RuntimeError("invalid host mapping")
    try:
        Path(r"C:\payload\unexpected.txt").write_text("probe", encoding="ascii")
    except PermissionError:
        pass
    else:
        raise RuntimeError("payload is writable")
    os.chdir(r"C:\out")
    runpy.run_module("verify_export", run_name="__main__")
