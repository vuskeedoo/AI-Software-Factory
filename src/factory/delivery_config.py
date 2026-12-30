"""Owner-installed profiles, destination bindings and the independent delivery policy."""

import json
import time
from pathlib import Path

from pydantic import BaseModel, ConfigDict, TypeAdapter, model_validator

from . import gates
from .deployments import Destination
from .github_app import GitHubTarget
from .repository import Application
from .store import Conflict, actor, fingerprint

STAGES = ("dev", "stage", "prod")
POLICY = Path(__file__).parent / "assets" / "delivery.rego"


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    application: Application | None = None
    github: GitHubTarget | None = None
    destinations: dict[str, Destination] = {name: Destination(account=name) for name in STAGES}

    @model_validator(mode="after")
    def check(self):
        if self.github and not self.application:
            raise ValueError("GitHub publication needs a mapped application")
        if not self.github and any(d.provider != "local" for d in self.destinations.values()):
            raise ValueError("Remote promotion requires a protected GitHub merge")
        if (
            set(self.destinations) != set(STAGES)
            or len({d.account for d in self.destinations.values()}) != 3
        ):
            raise ValueError("Dev, stage and prod need distinct accounts")
        return self


def load_profile(store, project):
    path = store.root / "delivery.json"
    if not path.exists():
        return Profile()
    try:
        profiles = TypeAdapter(dict[str, Profile]).validate_json(path.read_bytes())
        return profiles.get(project, Profile())
    except (OSError, ValueError) as exc:
        raise Conflict(
            "Invalid delivery.json. Check project, repository and environment settings."
        ) from exc


def policy_id():
    return fingerprint(POLICY.read_text(encoding="utf8"))


def check_operator(sql):
    user = actor.get()
    if (
        user != "local-owner"
        and not sql(
            "SELECT 1 FROM owners o JOIN guests g ON g.id=o.guest WHERE o.guest=? "
            "AND g.revoked=0 AND g.session IS NOT NULL AND g.expires>?",
            (user, int(time.time())),
        ).first()
    ):
        raise Conflict("The operator session has ended")
    return user


def authorize(run, action, target):
    if run["model"] == "fixture" and target != "local":
        raise Conflict("A fixture can only use the local simulator")
    values = {
        "human": True,
        "verified": True,
        "action": action,
        "target": target,
        "live_model": run["model"] != "fixture",
    }
    # No shell, user input, credentials or work item data in the policy expression.
    query = f"data.factory.delivery.allow with input as {json.dumps(values)}"
    try:
        data, status = gates._json(
            [*gates.tool("opa"), "eval", "--format", "json", "-d", str(POLICY), query],
            POLICY.parent,
        )
        rows = data["result"]
        if (
            status == 0
            and data.get("errors", []) == []
            and isinstance(rows, list)
            and len(rows) == 1
        ):
            expressions = rows[0]["expressions"]
            if (
                isinstance(expressions, list)
                and len(expressions) == 1
                and expressions[0]["text"] == query
                and expressions[0]["value"] is True
            ):
                return
    except gates.ERRORS + (IndexError,):
        pass
    raise Conflict("Delivery policy blocked this operation. Check OPA and the selected target.")
