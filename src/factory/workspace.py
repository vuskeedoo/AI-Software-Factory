"""Project an approved state into one local feature branch per work item."""

import os
import re
import subprocess
import tempfile
from pathlib import Path

from .sandbox import ASSETS, selector
from .store import Conflict, fingerprint

FILTER_ORDERS = (("tenant", "complete"), ("complete", "tenant"))


def git_environment():
    safe_env = {
        key: val
        for key, val in os.environ.items()
        if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOME"}
    }
    safe_env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_ALLOW_PROTOCOL="file",
    )
    return safe_env


def git_command(*args):
    return [
        "git",
        "-c",
        "core.hooksPath=" + os.devnull,
        "-c",
        "user.email=factory@example.invalid",
        "-c",
        "user.name=Local factory",
        "-c",
        "core.autocrlf=false",
        "-c",
        "core.fsmonitor=false",
        *args,
    ]


def _git(path, *args):
    return subprocess.run(
        git_command(*args),
        cwd=path,
        env=git_environment(),
        check=True,
        capture_output=True,
        encoding="utf8",
        timeout=20,
    ).stdout.strip()


def folder_for(store, run):
    if not re.fullmatch("[0-9a-f]{24}", run["id"]):
        raise Conflict("Invalid run")
    folder = store.root / "runs" / run["id"]
    if folder.resolve() != folder.absolute() or folder.is_junction():
        raise Conflict("Invalid workspace")
    return folder


def write_file(store, path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.resolve() != path.absolute():
        raise Conflict("Invalid workspace")
    # An interrupted staging file cannot collide with a subsequent attempt.
    with tempfile.NamedTemporaryFile(dir=store.root, delete=False) as f:
        tmp = Path(f.name)
        f.write(content.encode("utf8"))
    tmp.replace(path)


def documents(run):
    return {f"docs/specs/{run['id']}/{kind}.md": body for kind, body in run["documents"].items()}


def matches(path, body):
    return (
        path.is_file()
        and path.resolve() == path.absolute()
        and path.read_bytes() == body.encode("utf8")
    )


def project_files(store, run):
    folder = folder_for(store, run)
    for name, body in documents(run).items():
        path = folder / name
        if not path.exists():
            write_file(store, path, body)
        elif not matches(path, body):
            raise Conflict("A work item changed on disk. Review it in a new run.")
    return folder


def check_files(store, run):
    folder = folder_for(store, run)
    for name, body in documents(run).items():
        if not matches(folder / name, body):
            raise Conflict("Work item no longer matches the reviewed revision")


def revision(run, stage):
    docs = {k: v for k, v in run["documents"].items() if stage == "plan" or k != "plan"}
    return fingerprint([run["id"], run["project"], run["mode"], run["model"], stage, "local", docs])


def seed():
    return {
        "selector.py": selector(["complete"]),
        **{
            name: (ASSETS / name).read_text(encoding="utf8")
            for name in ("export_service.py", "demo.yaml")
        },
    }


def inspect_tree(folder, files, *, initial=False):
    # Check ignored files as well as staged changes. Never adopt an operator's extra file.
    for path in folder.rglob("*"):
        rel = path.relative_to(folder)
        if path.is_symlink() or path.is_junction():
            raise Conflict("Link in local revision")
        if rel.parts[0] == ".git":
            continue
        if not path.is_dir() and rel.as_posix() not in files:
            raise Conflict("Unexpected file in local revision")
    for name, body in files.items():
        path = folder / name
        if initial and not path.exists():
            continue
        if not matches(path, body):
            raise Conflict("Local revision changed. Preserve edits and inspect the run.")
    if _git(folder, "diff", "--name-only") or _git(folder, "ls-files", "--deleted"):
        raise Conflict("Index differs from the local revision")


def validate_head(folder, files):
    tracked = set(_git(folder, "ls-tree", "-r", "--name-only", "HEAD").splitlines())
    if tracked != set(files) or _git(folder, "status", "--porcelain", "--untracked-files=all"):
        raise Conflict("Git revision or workspace changed during verification")
    inspect_tree(folder, files)


def feature(store, run):
    check_files(store, run)
    folder = folder_for(store, run)
    base = seed()
    docs = documents(run)
    desired = {**base, **docs, "selector.py": run["proposal"]}
    previous = {**base, **docs, "selector.py": run.get("code", base["selector.py"])}
    branch = "feature/" + run["id"]
    if not (folder / ".git").exists():
        _git(folder, "init", "--template=", "--initial-branch=main")
    if (
        not (folder / ".git").is_dir()
        or (folder / ".git").resolve() != (folder / ".git").absolute()
    ):
        raise Conflict("Invalid Git directory")
    current = _git(folder, "branch", "--show-current")
    if current == "main" and "git" not in run:
        if not _git(folder, "branch", "--list", "main"):
            inspect_tree(folder, previous, initial=True)
            if set(_git(folder, "ls-files").splitlines()) - set(base):
                raise Conflict("Unexpected staged file")
            for name, body in base.items():
                if not (folder / name).exists():
                    write_file(store, folder / name, body)
            _git(folder, "add", "--", *base)
            _git(
                folder,
                "commit",
                "--only",
                "-m",
                "Seed synthetic service with a known missing tenant filter",
                "--",
                *base,
            )
        inspect_tree(folder, previous)
        if set(_git(folder, "ls-tree", "-r", "--name-only", "HEAD").splitlines()) != set(
            base
        ) or _git(folder, "diff", "--cached", "--name-only"):
            raise Conflict("Unexpected baseline revision")
        _git(folder, "switch", "-c", branch)
    if _git(folder, "branch", "--show-current") != branch:
        raise Conflict("Unexpected local feature branch")
    head = _git(folder, "rev-parse", "HEAD")
    baseline = _git(folder, "rev-parse", "main")
    prior = run.get("git", {}).get("head", baseline)
    if run.get("git", {}).get("base", baseline) != baseline:
        raise Conflict("Baseline revision changed")
    if head != prior:
        # Crash after commit, before checkpoint. Only a complete, exact one-commit successor qualifies.
        if _git(folder, "rev-list", "--parents", "-n", "1", "HEAD").split() != [head, prior]:
            raise Conflict("Unexpected commit history")
        validate_head(folder, desired)
    else:
        source = folder / "selector.py"
        if matches(source, previous["selector.py"]) and not matches(source, desired["selector.py"]):
            inspect_tree(folder, previous)
            if _git(folder, "diff", "--cached", "--name-only"):
                raise Conflict("Unexpected staged changes")
            write_file(store, source, run["proposal"])
        # Resume between an authorized write and staging. A staged edit must match the proposal.
        staged = set(_git(folder, "diff", "--cached", "--name-only").splitlines())
        if _git(folder, "diff", "--cached", "--name-only", "--diff-filter=am"):
            raise Conflict("Unexpected staged edit")
        allowed = {"selector.py", *docs}
        if staged - allowed or (staged and _git(folder, "diff", "--name-only")):
            raise Conflict("Unexpected staged changes")
        for name in staged:
            mode, blob, stage = (
                _git(folder, "ls-files", "--stage", "--", name).split("\t")[0].split()
            )
            if (
                mode != "100644"
                or stage != "0"
                or blob != _git(folder, "hash-object", "--no-filters", "--", name)
            ):
                raise Conflict("Unexpected staged content")
        if not all(matches(folder / name, body) for name, body in desired.items()):
            raise Conflict("Local revision changed")
        _git(folder, "add", "--", *sorted(allowed))
        inspect_tree(folder, desired)
        if _git(folder, "diff", "--cached", "--name-only"):
            _git(
                folder,
                "commit",
                "--only",
                "-m",
                "Apply reviewed export request",
                "--",
                *sorted(allowed),
            )
        validate_head(folder, desired)
    return {
        "head": _git(folder, "rev-parse", "HEAD"),
        "base": baseline,
        "branch": branch,
        "patch": _git(folder, "diff", "main...HEAD"),
    }


def check_candidate(store, run):
    folder = folder_for(store, run)
    for ref, key in (("HEAD", "head"), ("main", "base")):
        if _git(folder, "rev-parse", ref) != run["git"][key]:
            raise Conflict("Git revision changed during verification")
    if _git(folder, "branch", "--show-current") != run["git"]["branch"]:
        raise Conflict("Unexpected local feature branch")
    validate_head(folder, {**seed(), **documents(run), "selector.py": run["code"]})
