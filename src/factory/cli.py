"""The CLI operates as the owner of the private local store."""

import argparse
import json
import os
import shutil
import socket
import sys

import httpx

from .agents import DEFAULT_MODEL, DEFAULT_REQUEST, MODELS, MODES, Request
from .display_time import readable
from .gates import cache_dir, tool
from .store import Conflict, Limits, Store


def parser():
    p = argparse.ArgumentParser(prog="factory")
    p.add_argument("--raw-timestamps", action="store_true", help="Keep machine timestamps in JSON")
    c = p.add_subparsers(dest="command", required=True)
    c.add_parser("timezone", help="Show or set this factory's display time zone").add_argument(
        "zone", nargs="?", help="IANA name, for example America/Los_Angeles"
    )
    c.add_parser("logs", help="Show operator events or a run's history").add_argument(
        "id", nargs="?", default="operator"
    )
    delivery = c.add_parser("delivery", help="Inspect the current review or apply one decision")
    delivery.add_argument("id")
    delivery.add_argument("action", nargs="?")
    delivery.add_argument("revision", nargs="?")
    delivery.add_argument("--reason", default="")
    for name in ("init", "doctor", "login"):
        c.add_parser(name)
    start = c.add_parser("start")
    start.add_argument("--port", type=int, default=8765)
    start.add_argument("--login", action="store_true")
    for name in MODES:
        task = c.add_parser(name)
        task.add_argument("request", nargs="?", default=DEFAULT_REQUEST)
        task.add_argument("--project", default="documents")
        task.add_argument(
            "--model",
            choices=MODELS,
            default=DEFAULT_MODEL,
            help="Local model, defaults to %(default)s",
        )
    for name in ("status", "work", "approve", "remember", "release"):
        task = c.add_parser(name)
        task.add_argument("id", nargs="?" if name == "status" else None)
        if name in ("approve", "remember"):
            task.add_argument("revision")
    revise = c.add_parser("revise")
    revise.add_argument("id")
    revise.add_argument("revision")
    revise.add_argument("answer")
    m = c.add_parser("memory")
    m.add_argument("--project", default="documents")
    m.add_argument("--retire")
    cfg = c.add_parser("configure")
    cfg.add_argument("--version", type=int)
    cfg.add_argument("--scope", default="")
    cfg.add_argument("--reason", default="Local operator change")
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
        models = [m["name"] for m in tags if m["name"] in MODELS and m["name"] != "fixture"]
    except (httpx.HTTPError, KeyError, ValueError):
        models = []
    return {
        "models": models,
        "wsb_cli": os.name == "nt" and bool(shutil.which("wsb.exe")),
        "git": bool(shutil.which("git")),
        "tools": {name: bool(shutil.which(tool(name)[0])) for name in ("checkov", "opa", "trivy")},
        "trivy_db": (cache_dir() / "db" / "trivy.db").is_file(),
        "note": "Availability only. The isolated guest and security evidence are checked during build.",
    }


def run(args, store):
    name = args.command
    if name == "timezone":
        zone = store.zone() if args.zone is None else store.set_zone(args.zone)
        return {"timezone": zone.key}
    if name == "logs":
        return store.history(args.id)
    if name == "delivery":
        from .delivery import Decision, Delivery

        delivery = Delivery(store)
        if not args.action:
            return delivery.view(args.id)
        decision = Decision(action=args.action, revision=args.revision, reason=args.reason)
        return delivery.decide(args.id, decision, cli=True)
    if name == "init":
        return {"home": str(store.root), **store.config()}
    if name == "doctor":
        return doctor()
    if name == "start":
        import uvicorn

        from .api import app_for

        with socket.socket() as listener:
            listener.bind(("127.0.0.1", args.port))
            if args.login:
                if not sys.stdout.isatty():
                    raise Conflict("Use a private interactive terminal for the operator code")
                ticket = readable(store.invite("operator", 8, operator=True), store.zone())
                print(f"One-time code   {ticket['code']}")
                print(f"Redeem before   {ticket['redeem_until']}")
                print(f"Session expires {ticket['expires']}", flush=True)
            else:
                print(
                    "Use 'factory login' in another terminal to issue an operator code.", flush=True
                )
            config = uvicorn.Config(
                app_for(store),
                host="127.0.0.1",
                port=args.port,
                proxy_headers=False,
                access_log=False,
            )
            uvicorn.Server(config).run(sockets=[listener])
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
        data = store.config(args.version, args.scope)
        raw = data["limits"]
        for item in args.set:
            k, v = item.split("=", 1)
            raw[k] = int(v)
        limits = Limits(**raw)
        if args.apply is not None:
            return store.configure(args.apply, limits, args.scope, args.reason)
        return store.configure(
            store.config()["version"], limits, args.scope, args.reason, preview=True
        )
    if name == "grafana":
        from .observability import export

        return {"snapshot": export(store, args.output)}
    if name == "status":
        return store.detail(args.id) if args.id else store.recent()
    if name == "remember":
        return {"decision": store.remember(args.id, args.revision)}
    if name == "release":
        raise Conflict(
            "Direct release is disabled. Inspect the next decision with factory delivery."
        )
    from .flow import Factory

    factory = Factory(store)
    if name == "revise":
        return factory.work(factory.revise(args.id, args.revision, args.answer)["id"])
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
        store = Store()
        output = run(args, store)
        if output is not None and not args.raw_timestamps:
            output = readable(output, store.zone())
    except (Conflict, ValueError) as exc:
        p.error(str(exc))
    if output is not None:
        print(json.dumps(output, indent=2))
        if isinstance(output, dict) and output.get("phase") == "paused":
            raise SystemExit(2)
