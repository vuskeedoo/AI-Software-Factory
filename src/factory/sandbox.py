"""Windows Sandbox qualification and execution for the bounded export example."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from pydantic import BaseModel, ConfigDict, Field

ASSETS = Path(__file__).parent / "assets"
PREDICATES = {
    "tenant": 'row["tenant"] == tenant',
    "complete": 'row["status"] == "complete"',
}


def selector(filters: list[str]) -> str:
    """Only trusted fragments are executable. Never interpolate model text."""
    if len(filters) > len(PREDICATES) or len(filters) != len(set(filters)):
        raise ValueError("invalid predicate count")
    if not set(filters) <= PREDICATES.keys():
        raise ValueError("unknown filter")
    expr = " and ".join(PREDICATES[name] for name in filters) or "True"
    return f"def select(rows, tenant):\n    return [row for row in rows if {expr}]\n"


class Proof(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    passed: bool
    ms: int = Field(ge=0, le=120000)
    peak_bytes: int = Field(ge=0, le=2**31)


def _stage_runtime(folder: Path):
    root = Path(sys.base_prefix)
    name = f"python{sys.version_info.major}{sys.version_info.minor}"
    for path in (root / "python.exe", root / f"{name}.dll", *root.glob("vcruntime140*.dll")):
        shutil.copyfile(path, folder / path.name)
    for path in (root / "DLLs").glob("*"):
        if path.name in {
            "_ctypes.pyd",
            "_decimal.pyd",
            "_sqlite3.pyd",
            "sqlite3.dll",
            "unicodedata.pyd",
        } or path.name.startswith("libffi"):
            shutil.copyfile(path, folder / path.name)
    library = root / "Lib"
    with zipfile.ZipFile(folder / f"{name}.zip", "w") as archive:
        for src in library.rglob("*.py"):
            rel = src.relative_to(library)
            if rel.parts[0] in {"site-packages", "ensurepip", "test", "idlelib", "venv", "tkinter"}:
                continue
            if not src.resolve().is_relative_to(library.resolve()):
                raise ValueError("invalid stdlib file")
            archive.write(src, rel.as_posix())
    (folder / f"{name}._pth").write_text(f"{name}.zip\n.\n", encoding="ascii")


def configuration(payload: Path, output: Path) -> str:
    return (
        "<Configuration><VGpu>Disable</VGpu><Networking>Disable</Networking>"
        "<ClipboardRedirection>Disable</ClipboardRedirection><MemoryInMB>2048</MemoryInMB>"
        "<AudioInput>Disable</AudioInput><VideoInput>Disable</VideoInput>"
        "<PrinterRedirection>Disable</PrinterRedirection><MappedFolders>"
        f"<MappedFolder><HostFolder>{escape(str(payload))}</HostFolder>"
        r"<SandboxFolder>C:\payload</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder>"
        f"<MappedFolder><HostFolder>{escape(str(output))}</HostFolder>"
        r"<SandboxFolder>C:\out</SandboxFolder><ReadOnly>false</ReadOnly></MappedFolder>"
        "</MappedFolders></Configuration>"
    )


def _wsb(command: str, sandbox_id: str, *args: str) -> dict:
    result = subprocess.run(
        ["wsb.exe", command, "--id", sandbox_id, *args, "--raw"],
        capture_output=True,
        timeout=90,
        check=True,
    )
    return json.loads(result.stdout or b"{}")


def check_exit(info):
    if not isinstance(info, dict) or type(info.get("ExitCode")) is not int:
        raise RuntimeError("invalid sandbox status")
    if info["ExitCode"] != 0:
        raise RuntimeError(f"guest qualification failed ({info['ExitCode']})")


def verify(code: str) -> dict:
    """Run one immutable, allowlisted sample. A stopped or failed probe never passes."""
    if code not in {
        selector(list(keys))
        for keys in ((), ("tenant",), ("complete",), ("tenant", "complete"), ("complete", "tenant"))
    }:
        raise ValueError("unsupported selector")
    if os.name != "nt" or not shutil.which("wsb.exe"):
        raise RuntimeError("Windows Sandbox unavailable")
    sandbox_id = str(uuid.uuid4())
    with tempfile.TemporaryDirectory(prefix="factory-probe-") as tmp:
        root = Path(tmp)
        payload, output = root / "input", root / "output"
        payload.mkdir()
        output.mkdir()
        marker = root / "host-only.txt"
        marker.write_text("probe", encoding="ascii")
        (payload / "host-marker.path").write_text(str(marker), encoding="utf8")
        _stage_runtime(payload)
        for filename in ("export_service.py", "verify_export.py", "probe.py"):
            shutil.copyfile(ASSETS / filename, payload / filename)
        (payload / "selector.py").write_text(code, encoding="ascii")
        _wsb("start", sandbox_id, "--config", configuration(payload, output))
        try:
            # This is the disposable guest's built-in account. The host never runs the patch.
            info = _wsb(
                "exec",
                sandbox_id,
                "-r",
                "System",
                "-c",
                r"C:\Windows\System32\cmd.exe /d /c C:\payload\python.exe -I -B C:\payload\probe.py > C:\out\log.txt 2>&1",
            )
            check_exit(info)
        finally:
            _wsb("stop", sandbox_id)
        result = output / "result.json"
        meta = result.lstat()
        if (
            not stat.S_ISREG(meta.st_mode)
            or meta.st_nlink != 1
            or meta.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or meta.st_size > 512
        ):
            raise ValueError("invalid guest output")
        return Proof.model_validate_json(result.read_bytes()).model_dump()
