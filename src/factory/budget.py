"""A local policy tree. Each more specific profile can only narrow its parent."""

import json
import re
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Conflict(Exception):
    """Return an actionable reason without exposing subprocess output or prompts."""


class Busy(Conflict):
    """A durable job can wait until local capacity becomes available."""


class Limits(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    project_tokens_daily: int = Field(default=240000, ge=0, le=10_000_000)
    run_tokens: int = Field(default=96000, ge=0, le=2_000_000)
    seconds: int = Field(default=1200, ge=30, le=7200)
    repairs: int = Field(default=3, ge=0, le=3)
    workers: int = Field(default=2, ge=1, le=8)
    external_usd: Literal[0] = 0


STEPS = {
    "intake": "orchestrator",
    "draft_spec": "orchestrator",
    "plan": "architect",
    "draft_plan": "architect",
    "engineer": "engineer",
    "commit": "engineer",
    "platform": "platform",
    "scan": "platform",
    "qa": "qa",
    "negative": "qa",
    "verify": "qa",
    "review": "reviewer",
}


def capacity(sql, run, role):
    """An existing lease keeps its place on reductions. A new entrant joins last."""
    active = sql(
        "SELECT r.id,s.scope FROM runs r JOIN worker_slots s ON r.id=s.run WHERE r.until>? ORDER BY r.rowid",
        (int(time.time()),),
    ).all()
    path = profile(run, role)
    parts = path.split("/")
    for depth in range(len(parts) + 1):
        scope = "/".join(parts[:depth])
        holders = [
            rid
            for rid, held in active
            if not scope or held == scope or held.startswith(scope + "/")
        ]
        position = holders.index(run["id"]) if run["id"] in holders else len(holders)
        if position >= read_limits(sql, scope)["limits"]["workers"]:
            return False
    return True


def profile(run, role=None):
    return "/".join(p for p in [run["project"], run.get("mode"), role] if p)


def read_limits(sql, scope="", version=None):
    if scope:
        from .agents import MODES, ROLES

        parts = scope.split("/")
        if (
            len(parts) > 3
            or not re.fullmatch("[a-z][a-z0-9-]{0,39}", parts[0])
            or len(parts) > 1
            and parts[1] not in MODES
            or len(parts) > 2
            and parts[2] not in ROLES
        ):
            raise Conflict("Use project, project/workflow or project/workflow/agent")
    row = sql(
        "SELECT version,body FROM budgets WHERE version=COALESCE(?,(SELECT MAX(version) FROM budgets))",
        (version,),
    ).first()
    if not row:
        raise Conflict("Unknown settings version")
    version, body = row
    effective = Limits.model_validate_json(body).model_dump()
    if scope:
        for i in range(1, len(parts) + 1):
            item = sql(
                "SELECT body FROM profiles WHERE scope=? AND version<=? ORDER BY version DESC LIMIT 1",
                ("/".join(parts[:i]), version),
            ).scalar()
            if item:
                for key, value in Limits.model_validate_json(item).model_dump().items():
                    effective[key] = min(effective[key], value)
    return {"version": version, "scope": scope, "limits": effective}


def usage(sql, run):
    now = int(time.time())
    used = sql("SELECT coalesce(sum(tokens),0) FROM usage WHERE run=?", (run["id"],)).scalar()
    day = sql(
        "SELECT coalesce(sum(tokens),0) FROM usage WHERE project=? AND ts>=?",
        (run["project"], now - now % 86400),
    ).scalar()
    return {
        "run_tokens": used,
        "project_tokens_daily": day,
        "seconds": run.get("active_ms", 0) / 1000,
        "repairs": run.get("repairs", 0),
    }


def remaining(sql, run, limits):
    return {key: max(0, limits[key] - value) for key, value in usage(sql, run).items()}


class Budgets:
    def config(self, version=None, scope=""):
        with self.tx() as sql:
            return read_limits(sql, scope, version)

    def configure(
        self, previous, limits: Limits, scope="", reason="Local operator change", *, preview=False
    ):
        with self.tx() as sql:
            current = read_limits(sql, scope)
            if current["version"] != previous:
                raise Conflict("Settings changed. Reload before applying.")
            if not reason.strip() or len(reason) > 160:
                raise Conflict("Provide a short reason without sensitive data")
            root = read_limits(sql)["limits"]
            values = limits.model_dump()
            if scope:
                parent = read_limits(sql, scope.rpartition("/")[0])["limits"]
                if any(values[key] > parent[key] for key in values):
                    raise Conflict("Cannot exceed the inherited ceiling")
            changes = {
                key: [current["limits"][key], value]
                for key, value in values.items()
                if value != current["limits"][key]
            }
            affected = []
            for (body,) in sql(
                "SELECT body FROM runs WHERE phase IN ('queued','spec','planning','plan','building',"
                "'paused','waiting','review_ready','fixture_verified')"
            ):
                run = json.loads(body)
                if run.get("delivery", {}).get("pending"):
                    continue
                path = profile(run)
                if scope and not (
                    path == scope or path.startswith(scope + "/") or scope.startswith(path + "/")
                ):
                    continue
                affected.append(run["id"])
            if preview:
                return {
                    "preview": True,
                    "version": previous,
                    "scope": scope,
                    "limits": values,
                    "changes": changes,
                    "affected_runs": affected,
                }
            sql(
                "INSERT INTO budgets VALUES (?,?)",
                (previous + 1, json.dumps(root if scope else values)),
            )
            if scope:
                sql(
                    "INSERT INTO profiles VALUES(?,?,?)",
                    (previous + 1, scope, limits.model_dump_json()),
                )
            self.event(
                sql,
                "operator",
                "budget",
                json.dumps(
                    {"version": previous + 1, "scope": scope, "reason": reason, "changes": changes}
                ),
            )
            return read_limits(sql, scope)

    def allowance(self, run, role=None):
        with self.tx() as sql:
            role = role or run.get("blocked_role") or STEPS.get(run.get("next"))
            data = read_limits(sql, profile(run, role))
            return {**data, "remaining": remaining(sql, run, data["limits"])}

    def enforce(self, run, role, lease):
        with self.tx() as sql:
            if not sql(
                "SELECT 1 FROM runs WHERE id=? AND lease=? AND until>?",
                (run["id"], lease, int(time.time())),
            ).scalar():
                raise Conflict("Lost worker lease")
            if not capacity(sql, run, role):
                raise Busy("Waiting for worker capacity")
            sql("INSERT OR REPLACE INTO worker_slots VALUES (?,?)", (run["id"], profile(run, role)))
            self.check_budget(sql, run, role)

    @staticmethod
    def check_budget(sql, run, role):
        cap = read_limits(sql, profile(run, role))["limits"]
        consumed = usage(sql, run)
        for key, amount in consumed.items():
            # The last permitted repair can finish. Another attempt requires a new reservation.
            if amount > cap[key] or (amount == cap[key] and key != "repairs"):
                raise Conflict(f"Budget reached for {key}. Check local limits.")

    def reserve(self, run, amount, role=None):
        from .store import new_id

        with self.tx() as sql:
            now = int(time.time())
            limits = read_limits(sql, profile(run, role))["limits"]
            left = remaining(sql, run, limits)
            if min(left["run_tokens"], left["project_tokens_daily"]) < amount:
                raise Conflict("Local token limit reached")
            if sql("SELECT COUNT(*) FROM usage WHERE busy_until>?", (now,)).scalar():
                raise Busy("Waiting for the local inference slot")
            uid = new_id()
            sql(
                "INSERT INTO usage VALUES (?,?,?,?,?,?)",
                (uid, run["project"], run["id"], now, amount, now + 240),
            )
            return uid

    def settle(self, uid, actual):
        # A timeout is ambiguous. Hold the full reservation and let the inference lease expire.
        if actual is not None:
            with self.tx() as sql:
                sql("UPDATE usage SET tokens=?,busy_until=0 WHERE id=?", (actual, uid))

    def tokens(self, rid):
        with self.tx() as sql:
            return sql("SELECT coalesce(sum(tokens),0) FROM usage WHERE run=?", (rid,)).scalar()
