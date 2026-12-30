"""Local operator store. A write holds a SQLite reservation only for the state transition."""

import json
import os
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from sqlalchemy import URL, create_engine
from sqlalchemy.pool import NullPool

from .access import Access, fingerprint, new_id
from .budget import STEPS, Budgets, Conflict, Limits, capacity, profile
from .display_time import PACIFIC, time_zone

actor = ContextVar("factory_actor", default="local-owner")
WORKABLE = {"queued", "planning", "building", "paused", "waiting"}


def home():
    return Path(os.environ.get("FACTORY_HOME", Path.home() / ".ai-software-factory")).resolve()


SCHEMA = [
    "CREATE TABLE IF NOT EXISTS environments(slot TEXT PRIMARY KEY, version INTEGER, body TEXT, operation TEXT)",
    "CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS worker_slots(run TEXT PRIMARY KEY,scope TEXT)",
    "CREATE TABLE IF NOT EXISTS profiles(version INTEGER PRIMARY KEY, scope TEXT, body TEXT)",
    "CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, project TEXT, phase TEXT, body TEXT, updated INTEGER, lease TEXT, until INTEGER)",
    "CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, ts INTEGER, run TEXT, kind TEXT, detail TEXT)",
    "CREATE TABLE IF NOT EXISTS decisions(id TEXT PRIMARY KEY, project TEXT, source TEXT, revision TEXT, rule TEXT, active INTEGER, expires INTEGER)",
    "CREATE TABLE IF NOT EXISTS budgets(version INTEGER PRIMARY KEY, body TEXT)",
    "CREATE TABLE IF NOT EXISTS usage(id TEXT PRIMARY KEY, project TEXT, run TEXT, ts INTEGER, tokens INTEGER, busy_until INTEGER)",
    "CREATE TABLE IF NOT EXISTS guests(id TEXT PRIMARY KEY, name TEXT, code TEXT UNIQUE, redeem_until INTEGER, expires INTEGER, session TEXT UNIQUE, revoked INTEGER)",
    "CREATE TABLE IF NOT EXISTS attempts(ts INTEGER)",
    "CREATE TABLE IF NOT EXISTS owners(guest TEXT PRIMARY KEY)",
]


class Store(Budgets, Access):
    def __init__(self, root=None):
        self.root = Path(root or home()).resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.engine = create_engine(
            URL.create("sqlite", database=str(self.root / "factory.db")),
            connect_args={"timeout": 10},
            poolclass=NullPool,
        )
        with self.tx() as sql:
            for statement in SCHEMA:
                sql(statement)
            if "actor" not in {row[1] for row in sql("PRAGMA table_info(events)")}:
                sql("ALTER TABLE events ADD COLUMN actor TEXT")
            sql("INSERT OR IGNORE INTO budgets VALUES (1,?)", (Limits().model_dump_json(),))

    @contextmanager
    def read_only(self):
        with self.engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA query_only=ON")
            yield conn.exec_driver_sql

    @contextmanager
    def tx(self):
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            yield conn.exec_driver_sql

    @staticmethod
    def event(sql, run, kind, detail=""):
        sql(
            "INSERT INTO events(ts,run,kind,detail,actor) VALUES(?,?,?,?,?)",
            (int(time.time()), run, kind, detail, actor.get()),
        )

    def zone(self):
        with self.engine.connect() as conn:
            name = conn.exec_driver_sql("SELECT value FROM settings WHERE name='timezone'").scalar()
        return time_zone(name or PACIFIC)

    def set_zone(self, name):
        zone = time_zone(name)
        with self.tx() as sql:
            sql("INSERT OR REPLACE INTO settings VALUES ('timezone',?)", (zone.key,))
            self.event(sql, "operator", "time zone changed", zone.key)
        return zone

    def history(self, run):
        with self.tx() as sql:
            return [
                dict(x)
                for x in sql(
                    "SELECT seq,ts,kind,detail,actor FROM events WHERE run=? ORDER BY seq", (run,)
                ).mappings()
            ]

    def create(self, run, previous=None):
        with self.tx() as sql:
            if previous:
                prior_id, revision = previous
                old = self.read(sql, prior_id)
                if (
                    old["phase"] not in {"spec", "plan"}
                    or old["revision"] != revision
                    or old["project"] != run["project"]
                ):
                    raise Conflict("Only the current draft can be revised")
                self.validate(sql, old)
                old.update(phase="superseded", replacement=run["id"])
                run["revises"] = prior_id
                sql(
                    "UPDATE runs SET phase='superseded',body=?,updated=? WHERE id=?",
                    (json.dumps(old), int(time.time()), prior_id),
                )
                sql("UPDATE decisions SET active=0 WHERE source=?", (prior_id,))
                self.event(sql, prior_id, "superseded", run["id"])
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

    def detail(self, rid):
        run = self.get(rid)
        return {
            **run,
            "history": self.history(rid),
            "tokens": self.tokens(rid),
            "allowance": self.allowance(run),
            "resumable": run["phase"] in WORKABLE,
        }

    def waiting(self):
        with self.read_only() as sql:
            now = int(time.time())
            if sql("SELECT 1 FROM usage WHERE busy_until>? LIMIT 1", (now,)).scalar():
                return None
            return sql(
                "SELECT id FROM runs WHERE phase='waiting' AND until<=? ORDER BY updated,rowid LIMIT 1",
                (now,),
            ).scalar()

    def claim(self, rid):
        with self.tx() as sql:
            now = int(time.time())
            run = self.read(sql, rid)
            if run["phase"] not in WORKABLE:
                raise Conflict("Run is at a decision or has finished")
            prior, until, updated = sql(
                "SELECT lease,until,updated FROM runs WHERE id=?", (rid,)
            ).one()
            if until > now:
                raise Conflict("A worker holds this run")
            if prior:
                # A dead worker never settled this interval. Bound the charge by its lease.
                charge = max(0, min(600, now - updated)) * 1000
                run["active_ms"] += charge
                self.event(sql, rid, "reconciled abandoned worker", str(charge))
            role = STEPS[run["next"]]
            if not capacity(sql, run, role):
                run["phase"] = "waiting"
                sql(
                    "UPDATE runs SET body=?,phase='waiting',updated=?,lease=NULL,until=0 WHERE id=?",
                    (json.dumps(run), now, rid),
                )
                self.event(sql, rid, "waiting", "worker capacity")
                return run, None
            lease = new_id()
            if not sql(
                "UPDATE runs SET lease=?,until=?,updated=?,body=? WHERE id=? AND until<=?",
                (lease, now + 600, now, json.dumps(run), rid, now),
            ).rowcount:
                raise Conflict("A worker holds this run")
            sql("INSERT OR REPLACE INTO worker_slots VALUES (?,?)", (rid, profile(run, role)))
            self.event(sql, rid, "claimed")
            return run, lease

    def checkpoint(self, run, lease, step, finished=False):
        with self.tx() as sql:
            now = int(time.time())
            if step == "review" and finished:
                self.validate(sql, run)
                self.check_budget(sql, run, "reviewer")
            if finished:
                sql("DELETE FROM worker_slots WHERE run=?", (run["id"],))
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

    @staticmethod
    def check_sources(sql, run):
        for rule in run["memory"]:
            if not sql(
                "SELECT 1 FROM decisions WHERE id=? AND project=? AND source=? AND revision=? AND active=1 AND expires>?",
                (rule["id"], run["project"], rule["source"], rule["revision"], int(time.time())),
            ).scalar():
                raise Conflict("A source was retired or expired. Replan with fresh context.")

    def validate(self, sql, run):
        from . import workspace

        self.check_sources(sql, run)
        workspace.check_files(self, run)
        for phase, digest in run["approvals"].items():
            if workspace.revision(run, phase) != digest:
                raise Conflict("Stale work item")

    def approve(self, rid, revision):
        with self.tx() as sql:
            run = self.read(sql, rid)
            phase = run["phase"]
            if phase not in {"spec", "plan"} or revision != run["revision"]:
                raise Conflict("Approval is stale or already consumed")
            self.validate(sql, run)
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
            if (
                run["phase"] == "superseded"
                or run.get("approvals", {}).get("spec") != revision
                or not revision
            ):
                raise Conflict("Only an approved specification can be promoted")
            self.validate(sql, run)
            uid = fingerprint([rid, revision])[:24]
            existing = sql("SELECT active,expires FROM decisions WHERE id=?", (uid,)).first()
            if existing and (not existing[0] or existing[1] <= time.time()):
                raise Conflict("Retired or expired rules require a new decision")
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
