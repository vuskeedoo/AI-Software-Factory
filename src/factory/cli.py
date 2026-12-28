"""The CLI operates as the owner of the private local store."""

import argparse
import json
import os
import shutil
from pathlib import Path

import httpx

from .agents import DEFAULT_REQUEST, Request
from .gates import tool
from .store import Conflict, Limits, Store


def parser():
    p = argparse.ArgumentParser(prog="factory")
    c = p.add_subparsers(dest="command", required=True)
    for name in ("init", "doctor", "login"):
        c.add_parser(name)
    c.add_parser("start").add_argument("--port", type=int, default=8765)
    for name in ("investigate", "specify", "plan", "build", "maintain", "review", "end-to-end"):
        task = c.add_parser(name)
        task.add_argument("request", nargs="?", default=DEFAULT_REQUEST)
        task.add_argument("--project", default="documents")
        task.add_argument(
            "--model", choices=("fixture", "qwen3:4b", "qwen3:8b"), default="qwen3:4b"
        )
    for name in ("status", "work", "approve", "remember", "release"):
        task = c.add_parser(name)
        task.add_argument("id", nargs="?" if name == "status" else None)
        if name in ("approve", "remember"):
            task.add_argument("revision")
    m = c.add_parser("memory")
    m.add_argument("--project", default="documents")
    m.add_argument("--retire")
    cfg = c.add_parser("configure")
    cfg.add_argument("--version", type=int)
    cfg.add_argument("--set", action="append", default=[], metavar="FIELD=VALUE")
    cfg.add_argument("--apply", type=int, metavar="CURRENT_VERSION")
    c.add_parser("grafana").add_argument("--output", default=".local/grafana")
    guests = c.add_parser("guest").add_subparsers(dest="action", required=True)
    guests.add_parser("list")
    guests.add_parser("revoke").add_argument("guest_id")
    invite = guests.add_parser("invite")
    invite.add_argument("name")
    invite.add_argument("--hours", type=int, default=24)
    return p


def doctor():
    try:
        with httpx.Client(trust_env=False, timeout=3) as client:
            tags = client.get("http://127.0.0.1:11434/api/tags").json()["models"]
        models = [m["name"] for m in tags if m["name"] in {"qwen3:4b", "qwen3:8b"}]
    except (httpx.HTTPError, KeyError, ValueError):
        models = []
    return {
        "models": models,
        "wsb_cli": os.name == "nt" and bool(shutil.which("wsb.exe")),
        "git": bool(shutil.which("git")),
        "tools": {name: bool(shutil.which(tool(name)[0])) for name in ("checkov", "opa", "trivy")},
        "trivy_db": (
            Path(os.getenv("FACTORY_TRIVY_CACHE", ".local/trivy-cache")) / "db" / "trivy.db"
        ).is_file(),
        "note": "Availability only. The isolated guest and security evidence are checked during build.",
    }


def run(args, store):
    name = args.command
    if name == "init":
        return {"home": str(store.root), **store.config()}
    if name == "doctor":
        return doctor()
    if name == "start":
        import uvicorn

        from .api import app_for

        print("Use 'factory login' in another terminal to issue an operator code.", flush=True)
        uvicorn.run(
            app_for(store), host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False
        )
        return
    if name == "login":
        return store.invite("operator", 8, operator=True)
    if name == "guest":
        if args.action == "invite":
            return store.invite(args.name, args.hours)
        if args.action == "revoke":
            store.revoke(args.guest_id)
        return store.visitors()
    if name == "memory":
        if args.retire:
            store.retire(args.retire)
        return store.recall(args.project)
    if name == "configure":
        data = store.config(args.version)
        raw = data["limits"]
        for item in args.set:
            k, v = item.split("=", 1)
            raw[k] = int(v)
        limits = Limits(**raw)
        if args.apply is not None:
            return store.configure(args.apply, limits)
        return {"preview": True, "current_version": store.config()["version"], **data}
    if name == "grafana":
        from .observability import export

        return {"snapshot": export(store, args.output)}
    if name == "status":
        return (
            {
                **store.get(args.id),
                "events": store.history(args.id),
                "tokens": store.tokens(args.id),
            }
            if args.id
            else store.recent()
        )
    if name == "remember":
        return {"decision": store.remember(args.id, args.revision)}
    if name == "release":
        raise Conflict("This local build stops at review. No release target is configured.")
    from .flow import Factory

    factory = Factory(store)
    if name == "approve":
        return factory.approve(args.id, args.revision)
    if name == "work":
        return factory.work(args.id)
    row = factory.submit(
        Request(project=args.project, model=args.model, request=args.request, mode=name)
    )
    return factory.work(row["id"])


def main():
    p = parser()
    args = p.parse_args()
    try:
        output = run(args, Store())
    except (Conflict, ValueError) as exc:
        p.error(str(exc))
    if output is not None:
        print(json.dumps(output, indent=2))
        if isinstance(output, dict) and output.get("phase") == "paused":
            raise SystemExit(2)
