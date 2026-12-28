"""Project an approved state into one local feature branch per work item."""

import os
import subprocess

from .sandbox import ASSETS, selector
from .store import Conflict, fingerprint


def _git(path, *args):
    safe_env = {key: val for key, val in os.environ.items() if not key.startswith("GIT_")}
    safe_env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    return subprocess.run(
        [
            "git",
            "-c",
            "core.hooksPath=" + os.devnull,
            "-c",
            "user.email=factory@example.invalid",
            "-c",
            "user.name=Local factory",
            "-c",
            "core.autocrlf=false",
            *args,
        ],
        cwd=path,
        env=safe_env,
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    ).stdout.strip()


def write_file(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink() or path.parent.is_symlink():
        raise Conflict("Invalid workspace")
    tmp = path.with_name(path.name + ".pending")
    with tmp.open("x", encoding="utf8", newline="\n") as f:
        f.write(content)
    tmp.replace(path)


def project_files(store, run):
    folder = store.root / "runs" / run["id"]
    if folder.is_symlink():
        raise Conflict("Invalid workspace")
    docs = folder / "docs" / "specs" / run["id"]
    for kind, body in run["documents"].items():
        path = docs / (kind + ".md")
        if path.exists():
            if path.read_text(encoding="utf8") != body:
                raise Conflict("A work item changed on disk. Review it in a new run.")
        else:
            write_file(path, body)
    return folder


def check_files(store, run):
    folder = store.root / "runs" / run["id"] / "docs" / "specs" / run["id"]
    for name, body in run["documents"].items():
        path = folder / (name + ".md")
        if not path.is_file() or path.is_symlink() or path.read_text(encoding="utf8") != body:
            raise Conflict("Work item no longer matches the reviewed revision")


def revision(run, stage):
    docs = {k: v for k, v in run["documents"].items() if stage == "plan" or k != "plan"}
    return fingerprint([run["id"], run["project"], run["mode"], run["model"], stage, "local", docs])


def feature(store, run):
    check_files(store, run)
    folder = store.root / "runs" / run["id"]
    source = folder / "selector.py"
    if not (folder / ".git").exists():
        _git(folder, "init", "--template=", "--initial-branch=main")
        for name in ("export_service.py", "demo.yaml"):
            write_file(folder / name, (ASSETS / name).read_text(encoding="utf8"))
        write_file(source, selector(["complete"]))
        _git(folder, "add", "--", "selector.py", "export_service.py", "demo.yaml")
        _git(folder, "commit", "-m", "Seed synthetic service with a known missing tenant filter")
    branch = "feature/" + run["id"]
    if _git(folder, "branch", "--show-current") == "main":
        _git(folder, "switch", "-c", branch)
    if _git(folder, "branch", "--show-current") != branch:
        raise Conflict("Unexpected local feature branch")
    if source.read_text(encoding="utf8") != run["code"]:
        write_file(source, run["code"])
    _git(folder, "add", "--", "selector.py", "docs")
    if _git(folder, "diff", "--cached", "--name-only"):
        _git(folder, "commit", "-m", "Limit completed exports to the authorized tenant")
    return {
        "head": _git(folder, "rev-parse", "HEAD"),
        "branch": branch,
        "patch": _git(folder, "diff", "main...HEAD", "--", "selector.py"),
    }


def check_candidate(store, run, *, require_scan=True):
    folder = store.root / "runs" / run["id"]
    if _git(folder, "rev-parse", "HEAD") != run["git"]["head"] or _git(
        folder, "status", "--porcelain"
    ):
        raise Conflict("Git revision or workspace changed during verification")
    contents = {"selector.py": run["code"]}
    for name in ("demo.yaml", "export_service.py"):
        contents[name] = (ASSETS / name).read_text(encoding="utf8")
    for name, expected in contents.items():
        path = folder / name
        if path.is_symlink() or path.read_text(encoding="utf8") != expected:
            raise Conflict("Verification inputs changed")
    if require_scan and run["scans"].get("code_digest") != fingerprint(run["code"]):
        raise Conflict("Scan revision changed")
