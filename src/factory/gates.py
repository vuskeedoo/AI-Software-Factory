"""Local evidence adapters. Use fixed binaries and never accept tool paths from a run."""

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
from email.parser import BytesHeaderParser
from functools import lru_cache
from hashlib import file_digest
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


def database(cache):
    meta = json.loads((cache / "db" / "metadata.json").read_text(encoding="utf8"))
    updated = meta["UpdatedAt"]
    age = dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(updated)
    if (
        not dt.timedelta() <= age <= dt.timedelta(days=3)
        or not (cache / "db" / "trivy.db").is_file()
    ):
        raise ValueError("expired or missing database")
    return updated


def cache_dir():
    return Path(os.environ.get("FACTORY_TRIVY_CACHE", ".local/trivy-cache")).resolve()


LOCK = Path(__file__).resolve().parents[2] / "requirements.lock"
ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError)


@lru_cache(maxsize=32)
def _binary_digest(path, size, modified):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def checkov_installation():
    # The Windows profile's dedicated environment has a version-independent launcher.
    checkov = Path(shutil.which(tool("checkov")[0]) or tool("checkov")[0])
    site = checkov.parent.parent / "Lib" / "site-packages"
    records = list(site.glob("checkov-*.dist-info/RECORD"))
    if len(records) != 1:
        raise ValueError("Checkov distribution not identified")
    metadata = records[0].with_name("METADATA")
    with metadata.open("rb") as stream:
        package = BytesHeaderParser().parse(stream)
    if package["Name"] != "checkov" or not package["Version"]:
        raise ValueError("Invalid Checkov package")
    root = site / "checkov"
    checks = sorted(
        path
        for path in (root / "kubernetes").rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.suffix not in {".pyc", ".pyo"}
    )
    if not checks:
        raise ValueError("Missing Kubernetes checks")
    return (
        package["Version"],
        site,
        [
            records[0],
            metadata,
            root / "main.py",
            root / "version.py",
            *checks,
        ],
    )


def environment(code):
    cache = cache_dir()
    db = database(cache)
    paths = [
        ASSETS / name
        for name in ("demo.yaml", "export_service.py", "verify_export.py", "probe.py", "gates.rego")
    ]
    paths.extend([LOCK, Path(__file__), ASSETS.parent / "sandbox.py", cache / "db" / "trivy.db"])
    _, package_root, distribution = checkov_installation()
    paths.extend(distribution)
    for name in ("checkov", "opa", "trivy"):
        for command in tool(name):
            paths.append(Path(shutil.which(command) or command))

    def digest(path):
        meta = path.stat()
        return _binary_digest(path, meta.st_size, meta.st_mtime_ns)

    relative_names = [p.relative_to(package_root).as_posix() for p in distribution]
    return fingerprint([code, db, sys.version, relative_names, [digest(p) for p in paths]])


def current(code, evidence):
    try:
        return (
            evidence.get("checkov") is True
            and evidence.get("trivy") is True
            and evidence.get("inputs") == environment(code)
        )
    except ERRORS:
        return False


def trivy_findings(report, packages):
    if (
        type(report["SchemaVersion"]) is not int
        or report["SchemaVersion"] != 2
        or report["ArtifactType"] != "filesystem"
        or report["ArtifactName"] != "."
        or not isinstance(report["Results"], list)
    ):
        raise ValueError("invalid Trivy artifact")
    found = set()
    issues = 0
    for row in report["Results"]:
        if not isinstance(row, dict) or not isinstance(row.get("Target"), str):
            raise TypeError("invalid result")
        if (row["Target"], row["Class"], row["Type"]) == ("requirements.txt", "lang-pkgs", "pip"):
            if not isinstance(row["Packages"], list):
                raise ValueError("invalid inventory")
            found.update(p["Name"] + "==" + p["Version"] for p in row["Packages"])
        elif row["Class"] != "secret" or not row.get("Secrets"):
            raise ValueError("unexpected result")
        for key in ("Vulnerabilities", "Secrets"):
            if not isinstance(row.get(key, []), list):
                raise TypeError("invalid findings")
            issues += len(row.get(key, []))
    if not found or found != packages:
        raise ValueError("incomplete dependency coverage")
    return issues


def scan(code):
    """Scan precisely the staged service and manifest, without passing repository credentials."""
    cache = cache_dir()
    evidence = {"checkov": False, "trivy": False, "code_digest": fingerprint(code)}
    try:
        evidence["inputs"] = environment(code)
        evidence["trivy_db"] = database(cache)
    except ERRORS:
        return {**evidence, "error": "Missing tools, Checkov installation or current database"}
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
            if (
                any(
                    type(summary[k]) is not int
                    for k in ("passed", "failed", "parsing_errors", "skipped", "resource_count")
                )
                or not isinstance(summary["checkov_version"], str)
                or summary["checkov_version"] != checkov_installation()[0]
            ):
                raise ValueError("malformed Checkov report")
            checks = data["results"]
            passed = checks["passed_checks"]
            evidence["checkov"] = (
                status == 0
                and data["check_type"] == "kubernetes"
                and summary["resource_count"] == 1
                and checks["failed_checks"] == []
                and checks["skipped_checks"] == []
                and checks["parsing_errors"] == []
                and isinstance(passed, list)
                and len(passed) == summary["passed"]
                and all(
                    row["check_result"]["result"] == "PASSED"
                    and row["file_path"] == "/demo.yaml"
                    and row["resource"] == "ConfigMap.synthetic.export-demo"
                    for row in passed
                )
                and "CKV_K8S_21" in {row["check_id"] for row in passed}
                and summary["passed"] > 0
                and summary["parsing_errors"] == summary["failed"] == summary["skipped"] == 0
            )
            evidence["iac_checks"] = summary["passed"]
            evidence["checkov_version"] = summary["checkov_version"]
        except ERRORS:
            evidence["checkov"] = False
            evidence["iac_error"] = "Checkov missing or report invalid"
        try:
            shutil.copyfile(LOCK, path / "requirements.txt")
            packages = set((path / "requirements.txt").read_text(encoding="utf8").splitlines())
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
                "--list-all-pkgs",
                "--disable-telemetry",
                "--format",
                "json",
                "--scanners",
                "secret,vuln",
                ".",
            ]
            report, status = _json(command, tmp)
            issues = trivy_findings(report, packages)
            version = report["Trivy"]["Version"]
            if not isinstance(version, str) or not version:
                raise ValueError("missing Trivy version")
            evidence["trivy"] = (
                status == 0 and issues == 0 and environment(code) == evidence["inputs"]
            )
            evidence["findings"] = issues
            evidence["packages"] = len(packages)
            evidence["trivy_version"] = version
        except ERRORS:
            evidence["trivy"] = False
            evidence["trivy_error"] = "Missing or invalid Trivy evidence, tool or offline database"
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
            rows = verdict["result"]
            if (
                status
                or verdict.get("errors", []) != []
                or not isinstance(rows, list)
                or len(rows) != 1
            ):
                return False
            expressions = rows[0]["expressions"]
            return (
                isinstance(expressions, list)
                and len(expressions) == 1
                and expressions[0]["text"] == "data.factory.allow"
                and expressions[0]["value"] is True
            )
        except (
            OSError,
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            IndexError,
            subprocess.SubprocessError,
        ):
            return False
