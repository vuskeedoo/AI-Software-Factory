"""Local evidence adapters. Use fixed binaries and never accept tool paths from a run."""

import datetime as dt
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .sandbox import ASSETS
from .store import fingerprint


def tool(name):
    folder = Path(os.environ.get("FACTORY_TOOLS", ".local")).resolve()
    win = os.name == "nt"
    if name == "checkov":
        scripts = folder / "iac" / ("Scripts" if win else "bin")
        if (scripts / "checkov").is_file():
            return [str(scripts / ("python.exe" if win else "python")), str(scripts / "checkov")]
    exe = folder / "bin" / (name + ".exe" if win else name)
    return [str(exe)] if exe.is_file() else [shutil.which(name) or name]


def _json(cmd, cwd):
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOME", "LANG", "LC_ALL"}
    }
    env.update(CHECKOV_SKIP_UPDATE_CHECK="true", PYTHONUTF8="1")
    completed = subprocess.run(cmd, cwd=cwd, env=env, timeout=100, capture_output=True, check=False)
    if completed.returncode not in (0, 1):
        raise ValueError("adapter failed")
    return json.loads(completed.stdout), completed.returncode


def scan(code):
    """Scan precisely the staged service and manifest, without passing repository credentials."""
    cache = Path(os.environ.get("FACTORY_TRIVY_CACHE", ".local/trivy-cache")).resolve()
    errors = (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError)
    evidence = {"checkov": False, "trivy": False, "code_digest": fingerprint(code)}
    with tempfile.TemporaryDirectory(prefix="factory-scan-") as tmp:
        path = Path(tmp)
        (path / "selector.py").write_text(code, encoding="ascii")
        for name in ("demo.yaml", "export_service.py"):
            shutil.copyfile(ASSETS / name, path / name)
        try:
            data, status = _json(
                [
                    *tool("checkov"),
                    "--compact",
                    "--quiet",
                    "--skip-download",
                    "--framework",
                    "kubernetes",
                    "-f",
                    "demo.yaml",
                    "-o",
                    "json",
                ],
                tmp,
            )
            summary = data["summary"]
            evidence["checkov"] = (
                status == 0
                and summary["passed"] > 0
                and summary["parsing_errors"] == summary["failed"] == summary["skipped"] == 0
            )
            evidence["iac_checks"] = summary["passed"]
            evidence["checkov_version"] = summary["checkov_version"]
        except errors:
            evidence["iac_error"] = "Checkov missing or report invalid"
        try:
            meta = json.loads((cache / "db" / "metadata.json").read_text(encoding="utf8"))
            age = dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(meta["UpdatedAt"])
            if not dt.timedelta() <= age <= dt.timedelta(days=3):
                raise ValueError("expired")
            command = [
                *tool("trivy"),
                "fs",
                "--cache-dir",
                str(cache),
                "--skip-db-update",
                "--skip-java-db-update",
                "--offline-scan",
                "--skip-version-check",
                "--no-progress",
                "--disable-telemetry",
                "--format",
                "json",
                "--scanners",
                "secret,vuln",
                ".",
            ]
            report, status = _json(command, tmp)
            issues = sum(
                len(row.get(k) or [])
                for row in report.get("Results") or []
                for k in ("Vulnerabilities", "Secrets")
            )
            evidence["trivy"] = (
                status == 0
                and report.get("SchemaVersion") == 2
                and report.get("ArtifactType") == "filesystem"
                and issues == 0
            )
            evidence["findings"] = issues
            evidence["trivy_db"] = meta["UpdatedAt"]
        except errors:
            evidence["trivy_error"] = "Trivy or recent offline database unavailable"
    return evidence


def authorize(decision):
    """Only OPA can return the local prepare-review verdict."""
    with tempfile.TemporaryDirectory(prefix="factory-opa-") as tmp:
        request = Path(tmp) / "decision.json"
        request.write_text(json.dumps(decision), encoding="ascii")
        try:
            verdict, status = _json(
                [
                    *tool("opa"),
                    "eval",
                    "--format",
                    "json",
                    "-d",
                    str(ASSETS / "gates.rego"),
                    "-i",
                    str(request),
                    "data.factory.allow",
                ],
                tmp,
            )
            return status == 0 and verdict["result"][0]["expressions"][0]["value"] is True
        except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.SubprocessError):
            return False
