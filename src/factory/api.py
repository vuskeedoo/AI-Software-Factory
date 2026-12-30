"""Loopback-only console, with separately scoped synthetic playback."""

import asyncio
import sqlite3
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .access import viewing_deadline
from .agents import DEFAULT_MODEL, MODELS
from .agents import Request as Work
from .delivery import Decision, Delivery, review_snapshot
from .display_time import readable, stamp, time_zone, zones
from .flow import Factory
from .store import Conflict, Limits, Store, actor

STATIC = Path(__file__).parent / "static"
COOKIE = "factory_session"


class Login(BaseModel):
    name: str = Field(max_length=64)
    code: str = Field(max_length=100)


class Invite(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    expires: int | None = None
    hours: int = Field(default=24, ge=1, le=168)


class Approval(BaseModel):
    revision: str = Field(pattern="^[0-9a-f]{64}$")


class TimeZone(BaseModel):
    timezone: str = Field(min_length=1, max_length=100)


class TimePreview(BaseModel):
    timezone: str | None = Field(default=None, min_length=1, max_length=100)
    hours: int = Field(default=0, ge=0, le=168)


class Clarification(Approval):
    answer: str = Field(min_length=1, max_length=1200)


class Change(BaseModel):
    version: int
    limits: Limits
    scope: str = ""
    reason: str = Field(min_length=1, max_length=160)


def require_person(person):
    if person is None:
        raise HTTPException(401, "Sign in to continue")
    return person


def principal(request: Request):
    return require_person(request.state.person)


signed_in = Depends(principal)


def operator(person=signed_in):
    if person["role"] != "operator":
        raise HTTPException(403, "Operator access required")
    return person


def process_waiting(store, factory):
    try:
        rid = store.waiting()
        if rid:
            factory.work(rid)
    except Conflict:
        return
    except OperationalError as exc:
        # A long operation may still own SQLite's writer slot. Try again next poll.
        if getattr(exc.orig, "sqlite_errorcode", None) not in (
            sqlite3.SQLITE_BUSY,
            sqlite3.SQLITE_LOCKED,
        ):
            raise


def app_for(store: Store, *, providers=None):
    async def serve_waiting():
        actor.set("queue-worker")
        while True:
            await asyncio.sleep(2)
            await asyncio.to_thread(process_waiting, store, factory)

    @asynccontextmanager
    async def lifespan(_):
        task = asyncio.create_task(serve_waiting())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.store = store
    factory = Factory(store)
    delivery = Delivery(store, providers)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def fence(request, call_next):
        request.state.person = store.principal(request.cookies.get(COOKIE, ""))
        person = request.state.person
        actor.set(person["id"] if person else "anonymous")
        if request.method not in {"GET", "HEAD"} and request.headers.get("x-factory") != "local":
            store.denied("missing request header", 403)
            return JSONResponse({"detail": "Missing request header"}, 403)
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            store.denied("cross-origin", 403)
            return JSONResponse({"detail": "Cross-origin request denied"}, 403)
        result = await call_next(request)
        if result.status_code in (401, 403, 404, 409) and request.url.path.startswith("/api/"):
            route = getattr(request.scope.get("route"), "name", "unknown")
            store.denied(route, result.status_code)
        result.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
            }
        )
        return result

    @app.exception_handler(Conflict)
    async def problem(request, exc):
        return JSONResponse({"detail": str(exc)}, 409)

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    def display(data):
        return readable(data, store.zone(), keep_raw=True)

    def session_info(person):
        if person["role"] == "operator":
            return {**person, "timezone": store.zone().key, "delivery_enabled": True}
        return person

    @app.post("/api/session")
    def signin(body: Login, response: Response):
        token = store.redeem(body.name, body.code)
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", path="/api")
        return session_info(require_person(store.principal(token)))

    @app.get("/api/session")
    def who(person=signed_in):
        return session_info(person)

    @app.post("/api/logout")
    def logout(response: Response, person=signed_in):
        store.revoke(person["id"])
        response.delete_cookie(COOKIE, path="/api")
        return {"signed_out": True}

    @app.get("/api/replay")
    def replay(person=signed_in):
        return {
            "label": "Synthetic replay",
            "steps": [
                ["Request", "Tenant A asks for a CSV of completed jobs."],
                ["Plan", "The owner approves an export limited to 10,000 rows and 15 minutes."],
                [
                    "Negative test",
                    "The seeded selector includes a completed row belonging to B. QA blocks review.",
                ],
                ["Repair", "The engineer adds the tenant predicate. Only A-001 remains."],
                ["Review", "Tests and policy checks pass. The release awaits a human."],
                [
                    "Recall",
                    "A later scheduling request recalls the boundary and asks about recipients. No approval carries over.",
                ],
            ],
        }

    guard = [Depends(operator)]

    @app.get("/api/timezone", dependencies=guard)
    def timezone():
        return {"timezone": store.zone().key, "choices": zones()}

    @app.post("/api/timezone/preview", dependencies=guard)
    def preview_time(data: TimePreview):
        zone = time_zone(data.timezone) if data.timezone else store.zone()
        at = viewing_deadline(int(time.time()), data.hours)
        return {"at": at, "display": stamp(at, zone)}

    @app.post("/api/timezone", dependencies=guard)
    def set_timezone(data: TimeZone):
        return {"timezone": store.set_zone(data.timezone).key}

    @app.get("/api/catalog", dependencies=guard)
    def catalog():
        return {"models": MODELS, "default_model": DEFAULT_MODEL}

    @app.get("/api/runs", dependencies=guard)
    def recent():
        return display(store.recent())

    @app.post("/api/runs", dependencies=guard)
    def create(data: Work):
        return factory.submit(data)

    @app.get("/api/runs/{rid}", dependencies=guard)
    def detail(rid: str):
        run = store.detail(rid)
        return display({**run, "review_snapshot": review_snapshot(run)})

    @app.get("/api/runs/{rid}/delivery", dependencies=guard)
    def review_delivery(rid: str):
        return display(delivery.view(rid))

    @app.post("/api/runs/{rid}/delivery", dependencies=guard)
    def decide_delivery(rid: str, body: Decision):
        return display(delivery.decide(rid, body))

    @app.post("/api/runs/{rid}/work", dependencies=guard)
    def advance(rid: str):
        return display(factory.work(rid))

    @app.post("/api/runs/{rid}/revise", dependencies=guard)
    def revise(rid: str, body: Clarification):
        return factory.revise(rid, body.revision, body.answer)

    @app.post("/api/runs/{rid}/approve", dependencies=guard)
    def approve(rid: str, body: Approval):
        return display(factory.approve(rid, body.revision))

    @app.post("/api/runs/{rid}/remember", dependencies=guard)
    def remember(rid: str, body: Approval):
        return {"decision": store.remember(rid, body.revision)}

    @app.get("/api/memory/{project}", dependencies=guard)
    def memory(project: str):
        return display(store.recall(project))

    @app.post("/api/retire/{uid}", dependencies=guard)
    def retire(uid: str):
        store.retire(uid)
        return {"retired": uid}

    @app.get("/api/limits", dependencies=guard)
    def limits(version: int | None = None, scope: str = ""):
        return store.config(version, scope)

    @app.post("/api/limits/preview", dependencies=guard)
    def preview(data: Change):
        return store.configure(data.version, data.limits, data.scope, data.reason, preview=True)

    @app.post("/api/limits", dependencies=guard)
    def configure(data: Change):
        return store.configure(data.version, data.limits, data.scope, data.reason)

    @app.get("/api/guests", dependencies=guard)
    def visitors():
        return display(store.visitors())

    @app.post("/api/guests", dependencies=guard)
    def invite(data: Invite):
        return display(store.invite(data.name, data.hours, expires=data.expires))

    @app.post("/api/guests/{uid}/revoke", dependencies=guard)
    def revoke(uid: str):
        store.revoke(uid)
        return {"revoked": True}

    return app
