"""Local operator store. A write holds a SQLite reservation only for the state transition."""

import hashlib
import json
import os
import secrets
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import URL, create_engine
from sqlalchemy.pool import NullPool


class Conflict(Exception):
    """Return an actionable reason without exposing subprocess output or prompts."""


class Limits(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    project_tokens_daily: int = Field(default=240000, ge=0, le=10_000_000)
    run_tokens: int = Field(default=96000, ge=0, le=2_000_000)
    seconds: int = Field(default=1200, ge=30, le=7200)
    repairs: int = Field(default=3, ge=0, le=3)
    workers: int = Field(default=2, ge=1, le=8)
    external_usd: Literal[0] = 0


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def new_id():
    return secrets.token_hex(12)


def home():
    return Path(os.environ.get("FACTORY_HOME", Path.home() / ".ai-software-factory")).resolve()


SCHEMA = [
    "CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, project TEXT, phase TEXT, body TEXT, updated INTEGER, lease TEXT, until INTEGER)",
    "CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, ts INTEGER, run TEXT, kind TEXT, detail TEXT)",
    "CREATE TABLE IF NOT EXISTS decisions(id TEXT PRIMARY KEY, project TEXT, source TEXT, revision TEXT, rule TEXT, active INTEGER, expires INTEGER)",
    "CREATE TABLE IF NOT EXISTS budgets(version INTEGER PRIMARY KEY, body TEXT)",
    "CREATE TABLE IF NOT EXISTS usage(id TEXT PRIMARY KEY, project TEXT, run TEXT, ts INTEGER, tokens INTEGER, busy_until INTEGER)",
    "CREATE TABLE IF NOT EXISTS guests(id TEXT PRIMARY KEY, name TEXT, code TEXT UNIQUE, redeem_until INTEGER, expires INTEGER, session TEXT UNIQUE, revoked INTEGER)",
    "CREATE TABLE IF NOT EXISTS attempts(ts INTEGER)",
    "CREATE TABLE IF NOT EXISTS owners(guest TEXT PRIMARY KEY)",
]


class Store:
    def __init__(self, root=None):
        self.root = Path(root or home())
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.engine = create_engine(
            URL.create("sqlite", database=str(self.root / "factory.db")),
            connect_args={"timeout": 10},
            poolclass=NullPool,
        )
        with self.tx() as sql:
            for statement in SCHEMA:
                sql(statement)
            sql("INSERT OR IGNORE INTO budgets VALUES (1,?)", (Limits().model_dump_json(),))

    @contextmanager
    def tx(self):
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            yield conn.exec_driver_sql

    @staticmethod
    def event(sql, run, kind, detail=""):
        sql(
            "INSERT INTO events(ts,run,kind,detail) VALUES(?,?,?,?)",
            (int(time.time()), run, kind, detail),
        )

    def history(self, run):
        with self.tx() as sql:
            return [
                dict(x)
                for x in sql(
                    "SELECT seq,ts,kind,detail FROM events WHERE run=? ORDER BY seq", (run,)
                ).mappings()
            ]

    def config(self, version=None):
        with self.tx() as sql:
            row = sql(
                "SELECT version,body FROM budgets WHERE version=COALESCE(?,(SELECT MAX(version) FROM budgets))",
                (version,),
            ).first()
        if not row:
            raise Conflict("Unknown settings version")
        return {"version": row[0], "limits": json.loads(row[1])}

    def configure(self, previous, limits: Limits):
        with self.tx() as sql:
            if sql("SELECT MAX(version) FROM budgets").scalar() != previous:
                raise Conflict("Settings changed. Reload before applying.")
            sql("INSERT INTO budgets VALUES (?,?)", (previous + 1, limits.model_dump_json()))
            self.event(sql, "operator", "budget", str(previous + 1))
        return self.config()

    @staticmethod
    def limits(sql):
        return Limits.model_validate_json(
            sql("SELECT body FROM budgets ORDER BY version DESC LIMIT 1").scalar()
        )

    def create(self, run):
        with self.tx() as sql:
            sql(
                "INSERT INTO runs VALUES(?,?,?,?,?,NULL,0)",
                (run["id"], run["project"], run["phase"], json.dumps(run), int(time.time())),
            )
            self.event(sql, run["id"], "created", run["mode"])

    def recent(self):
        with self.tx() as sql:
            return [
                dict(x)
                for x in sql(
                    "SELECT id,project,phase,updated FROM runs ORDER BY updated DESC,rowid DESC LIMIT 100"
                ).mappings()
            ]

    @staticmethod
    def read(sql, rid):
        row = sql("SELECT body FROM runs WHERE id=?", (rid,)).scalar()
        if not row:
            raise Conflict("Unknown run")
        return json.loads(row)

    def get(self, rid):
        with self.tx() as sql:
            return self.read(sql, rid)

    def claim(self, rid):
        now = int(time.time())
        with self.tx() as sql:
            run = self.read(sql, rid)
            if run["phase"] not in {"queued", "planning", "building", "paused"}:
                raise Conflict("Run is at a decision or has finished")
            if (
                sql("SELECT COUNT(*) FROM runs WHERE until>?", (now,)).scalar()
                >= self.limits(sql).workers
            ):
                raise Conflict("Worker limit reached")
            lease = new_id()
            if not sql(
                "UPDATE runs SET lease=?,until=? WHERE id=? AND until<=?",
                (lease, now + 600, rid, now),
            ).rowcount:
                raise Conflict("A worker holds this run")
            self.event(sql, rid, "claimed")
            return run, lease

    def checkpoint(self, run, lease, step, finished=False):
        now = int(time.time())
        with self.tx() as sql:
            if not sql(
                "UPDATE runs SET body=?,phase=?,updated=?,lease=?,until=? WHERE id=? AND lease=? AND until>?",
                (
                    json.dumps(run),
                    run["phase"],
                    now,
                    None if finished else lease,
                    0 if finished else now + 600,
                    run["id"],
                    lease,
                    now,
                ),
            ).rowcount:
                raise Conflict("Lost worker lease")
            self.event(sql, run["id"], step, run["phase"])

    def approve(self, rid, revision):
        with self.tx() as sql:
            run = self.read(sql, rid)
            phase = run["phase"]
            if phase not in {"spec", "plan"} or revision != run["revision"]:
                raise Conflict("Approval is stale or already consumed")
            run["approvals"][phase] = revision
            run["phase"] = "planning" if phase == "spec" else "building"
            run["next"] = "plan" if phase == "spec" else "engineer"
            sql(
                "UPDATE runs SET phase=?,body=?,updated=? WHERE id=?",
                (run["phase"], json.dumps(run), int(time.time()), rid),
            )
            self.event(sql, rid, "operator approved " + phase, revision)
            return run

    def remember(self, rid, revision):
        with self.tx() as sql:
            run = self.read(sql, rid)
            if run.get("approvals", {}).get("spec") != revision or not revision:
                raise Conflict("Only an approved specification can be promoted")
            uid = fingerprint([rid, revision])[:24]
            sql(
                "INSERT OR IGNORE INTO decisions VALUES (?,?,?,?,?,1,?)",
                (
                    uid,
                    run["project"],
                    rid,
                    revision,
                    run["boundary"],
                    int(time.time()) + 365 * 86400,
                ),
            )
            self.event(sql, rid, "operator promoted rule", uid)
            return uid

    def recall(self, project):
        with self.tx() as sql:
            return [
                dict(x)
                for x in sql(
                    "SELECT * FROM decisions WHERE project=? AND active=1 AND expires>? ORDER BY rowid DESC LIMIT 10",
                    (project, int(time.time())),
                ).mappings()
            ]

    def retire(self, uid):
        with self.tx() as sql:
            if not sql("UPDATE decisions SET active=0 WHERE id=? AND active=1", (uid,)).rowcount:
                raise Conflict("No active rule")
            self.event(sql, "operator", "retired", uid)

    def reserve(self, run, amount):
        now = int(time.time())
        with self.tx() as sql:
            cap = self.limits(sql)
            used = sql(
                "SELECT coalesce(sum(tokens),0) FROM usage WHERE run=?", (run["id"],)
            ).scalar()
            day = sql(
                "SELECT coalesce(sum(tokens),0) FROM usage WHERE project=? AND ts>=?",
                (run["project"], now - now % 86400),
            ).scalar()
            if used + amount > cap.run_tokens or day + amount > cap.project_tokens_daily:
                raise Conflict("Local token limit reached")
            if sql("SELECT COUNT(*) FROM usage WHERE busy_until>?", (now,)).scalar():
                raise Conflict("Local model busy. Retry later.")
            uid = new_id()
            sql(
                "INSERT INTO usage VALUES (?,?,?,?,?,?)",
                (uid, run["project"], run["id"], now, amount, now + 240),
            )
            return uid

    def settle(self, uid, actual):
        with self.tx() as sql:
            sql("UPDATE usage SET tokens=coalesce(?,tokens),busy_until=0 WHERE id=?", (actual, uid))

    def tokens(self, rid):
        with self.tx() as sql:
            return sql("SELECT coalesce(sum(tokens),0) FROM usage WHERE run=?", (rid,)).scalar()

    def invite(self, name, hours=24, *, operator=False):
        if not name.strip() or len(name) > 64 or not 1 <= hours <= 168:
            raise Conflict("Specify a guest and a window of 1–168 hours")
        now = int(time.time())
        uid, code = new_id(), secrets.token_urlsafe(24)
        with self.tx() as sql:
            sql(
                "INSERT INTO guests VALUES(?,?,?,?,?,NULL,0)",
                (uid, name, fingerprint(code), now + 900, now + 3600 * hours),
            )
            if operator:
                sql("INSERT INTO owners VALUES (?)", (uid,))
            self.event(sql, "operator", "operator login issued" if operator else "invited", uid)
        return {
            "id": uid,
            "name": name,
            "code": code,
            "redeem_until": now + 900,
            "expires": now + 3600 * hours,
        }

    def redeem(self, name, code):
        now = int(time.time())
        session = secrets.token_urlsafe(32)
        with self.tx() as sql:
            sql("DELETE FROM attempts WHERE ts<=?", (now - 60,))
            if sql("SELECT COUNT(*) FROM attempts").scalar() >= 10:
                raise Conflict("Too many attempts")
            sql("INSERT INTO attempts VALUES (?)", (now,))
            ok = sql(
                "UPDATE guests SET session=?,code=NULL WHERE name=? AND code=? AND revoked=0 AND redeem_until>? AND expires>?",
                (fingerprint(session), name, fingerprint(code), now, now),
            ).rowcount
            self.event(sql, "operator", "redeemed" if ok else "denied")
        if not ok:
            raise Conflict("Invalid or expired invitation")
        return session

    def authorized_guest(self, session):
        with self.tx() as sql:
            return bool(
                sql(
                    "SELECT 1 FROM guests WHERE session=? AND revoked=0 AND expires>?",
                    (fingerprint(session), int(time.time())),
                ).scalar()
            )

    def principal(self, session):
        with self.tx() as sql:
            row = sql(
                "SELECT g.id, o.guest FROM guests g LEFT JOIN owners o ON o.guest=g.id WHERE g.session=? AND g.revoked=0 AND g.expires>?",
                (fingerprint(session), int(time.time())),
            ).first()
            if not row:
                return None
            return {"id": row[0], "role": "operator" if row[1] else "guest"}

    def visitors(self):
        with self.tx() as sql:
            return [
                dict(x)
                for x in sql(
                    "SELECT id,name,expires,revoked,session IS NOT NULL AS enrolled FROM guests WHERE id NOT IN (SELECT guest FROM owners) ORDER BY rowid DESC"
                ).mappings()
            ]

    def revoke(self, uid):
        with self.tx() as sql:
            if not sql(
                "UPDATE guests SET revoked=1,session=NULL,code=NULL WHERE id=?", (uid,)
            ).rowcount:
                raise Conflict("Unknown visitor")
            self.event(sql, "operator", "guest revoked", uid)
