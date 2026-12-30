"""Import trusted local Git objects into a private bare repository. Never check out target code."""

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import workspace
from .store import Conflict, fingerprint


class Application(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: Path
    selector: str = Field(default="selector.py", pattern=r"^([a-zA-Z0-9_-]+/)*selector\.py$")

    @field_validator("path")
    @classmethod
    def absolute(cls, path):
        if not path.is_absolute() or str(path).startswith(("//", "\\\\")):
            raise ValueError("Use a trusted absolute local checkout")
        return path


def git(folder, *args, data=None):
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
            "USERPROFILE",
            "HOME",
            "LANG",
        }
    }
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_ALLOW_PROTOCOL="file",
    )
    try:
        return subprocess.run(
            [
                "git",
                "-c",
                "core.hooksPath=" + os.devnull,
                "-c",
                "core.fsmonitor=false",
                "-c",
                "user.name=Local factory",
                "-c",
                "user.email=factory@example.invalid",
                *args,
            ],
            cwd=folder,
            env=env,
            input=data,
            capture_output=True,
            timeout=25,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise Conflict("Cannot verify Git objects or refs. Check the configured checkout.") from exc


def oid(folder, *args, data=None):
    result = git(folder, *args, data=data).decode("ascii").strip()
    if not re.fullmatch("[0-9a-f]{40}", result):
        raise Conflict("Expected a SHA-1 Git object ID")
    return result


@dataclass(frozen=True)
class Repository:
    folder: Path
    base: str
    selector: str
    built_in: bool = False

    @classmethod
    def resolve(cls, store, run, app):
        if app is None:
            return cls(workspace.folder_for(store, run), run["git"]["base"], "selector.py", True)
        folder = app.path.resolve()
        if not (folder / ".git").is_dir():
            raise Conflict("Expected a trusted Git checkout with a main branch")
        base = oid(folder, "rev-parse", "refs/heads/main")
        record = git(folder, "ls-tree", base, "--", app.selector)
        if (
            not record.startswith(b"100644 blob ")
            or git(folder, "cat-file", "blob", base + ":" + app.selector)
            != workspace.seed()["selector.py"].encode()
        ):
            raise Conflict("The application needs the supported baseline selector on main")
        return cls(folder, base, app.selector)

    def identity(self):
        name = "built-in" if self.built_in else fingerprint(str(self.folder))
        return {"source": name, "base": self.base, "path": self.selector}

    def stage(self, store, run, revision):
        """Leave unrelated objects untouched. Export only the reviewed selector change."""
        key = run["id"] + "-" + revision[:16]
        root = store.root / "exports" / (key + ".git")
        if root.resolve() != root.absolute():
            raise Conflict("Unexpected export location")
        root.mkdir(parents=True, exist_ok=True)
        if not (root / "HEAD").exists():
            git(root, "init", "--bare", "--template=", "--initial-branch=main")
        git(
            root,
            "fetch",
            "--no-tags",
            "--no-recurse-submodules",
            "--no-write-fetch-head",
            str(self.folder),
            "refs/heads/main:refs/heads/main",
        )
        if oid(root, "rev-parse", "refs/heads/main") != self.base:
            raise Conflict("Application main changed during staging")
        git(root, "read-tree", self.base)
        blob = oid(root, "hash-object", "-w", "--stdin", data=run["code"].encode())
        git(root, "update-index", "--add", "--cacheinfo", "100644", blob, self.selector)
        tree = oid(root, "write-tree")
        branch = "factory/" + key
        ref = "refs/heads/" + branch
        if git(root, "for-each-ref", ref):
            head = oid(root, "rev-parse", ref)
        else:
            head = oid(
                root,
                "commit-tree",
                tree,
                "-p",
                self.base,
                "-m",
                "Restrict completed exports to their tenant",
            )
            git(root, "update-ref", ref, head, "0" * 40)
        pr = {
            "branch": branch,
            "base": self.base,
            "head": head,
            "tree": tree,
            "path": self.selector,
        }
        verify_export(store, pr, run["code"])
        return pr


def verify_export(store, pr, code, *, merged=False):
    key = pr["branch"].removeprefix("factory/")
    if not re.fullmatch("[a-f0-9]{24}-[a-f0-9]{16}", key):
        raise Conflict("Invalid delivery branch")
    root = store.root / "exports" / (key + ".git")
    head, base, path = pr["head"], pr["base"], pr["path"]
    if (
        root.resolve() != root.absolute()
        or oid(root, "rev-parse", "refs/heads/" + pr["branch"]) != head
        or oid(root, "rev-parse", "refs/heads/main")
        not in ({base, head} if merged is None else {head if merged else base})
        or oid(root, "rev-parse", head + "^{tree}") != pr["tree"]
        or git(root, "show", "-s", "--format=%P", head).decode().strip() != base
        or git(root, "diff-tree", "--no-commit-id", "--name-only", "-r", base, head)
        != (path + "\n").encode()
        or git(root, "cat-file", "blob", head + ":" + path) != code.encode()
    ):
        raise Conflict("Staged application or merge base changed")
    return root


def merge_local(store, pr, code):
    # A crash can leave the private ref updated before the SQLite receipt is durable.
    root = verify_export(store, pr, code, merged=None)
    if oid(root, "rev-parse", "refs/heads/main") != pr["head"]:
        git(root, "update-ref", "refs/heads/main", pr["head"], pr["base"])
    verify_export(store, pr, code, merged=True)
