"""Versioned release slots. Credentials belong to the operator's injected clients."""

import json
from dataclasses import dataclass
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field

from . import sandbox, workspace
from .store import Conflict, fingerprint


class Destination(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["local", "kubernetes", "enterprise"] = "local"
    account: str = Field(pattern=r"^[a-z][a-z0-9-]{0,60}[a-z0-9]$")


@dataclass(frozen=True)
class Slot:
    version: str
    release: dict


class Provider(Protocol):
    def read(self) -> Slot: ...
    def install(self, expected: Slot, desired: dict, operation: str) -> None: ...
    def healthy(self, release: dict) -> bool: ...


class Local:
    """Store data only. A local deployment never imports the application."""

    def __init__(self, sql, project, account):
        self.sql, self.key = sql, project + "/" + account

    def read(self):
        value = self.sql("SELECT version,body FROM environments WHERE slot=?", (self.key,)).first()
        return Slot(str(value[0]), json.loads(value[1])) if value else Slot("0", {})

    def install(self, expected, desired, operation):
        if self.read() != expected:
            raise Conflict("Destination changed. Refresh the review.")
        self.sql(
            "INSERT OR REPLACE INTO environments VALUES(?,?,?)",
            (self.key, int(expected.version) + 1, json.dumps(desired)),
        )

    def healthy(self, release):
        if self.read().release != release:
            return False
        if not release:
            return True
        files = release["files"]
        return release["artifact"] == fingerprint(files) and any(
            files == {**workspace.seed(), "selector.py": sandbox.selector(order)}
            for order in (["complete", "tenant"], ["tenant", "complete"])
        )


class Kubernetes:
    """A dedicated, mutable ConfigMap with one release key and a separate health reporter."""

    def __init__(self, client: httpx.Client, project, account):
        self.client = client
        self.path = f"/api/v1/namespaces/{account}/configmaps/{project}"

    def read(self):
        obj = self.client.get(self.path).raise_for_status().json()
        return Slot(obj["metadata"]["resourceVersion"], json.loads(obj["data"]["release"]))

    def install(self, expected, desired, operation):
        self.client.patch(
            self.path,
            headers={"Content-Type": "application/merge-patch+json"},
            json={
                "metadata": {"resourceVersion": expected.version},
                "data": {"release": json.dumps(desired, sort_keys=True)},
            },
        ).raise_for_status()

    def healthy(self, release):
        data = self.client.get(self.path + "-health").raise_for_status().json()["data"]
        if data["operation"] != release.get("operation", "empty") or data["ready"] not in (
            "true",
            "false",
        ):
            raise Conflict("Waiting for a matching Kubernetes health report")
        return data["ready"] == "true"


class Enterprise:
    """HTTP contract for an existing enterprise release service with conditional writes."""

    def __init__(self, client: httpx.Client, project, account):
        self.client = client
        self.path = f"/accounts/{account}/projects/{project}/release"

    def read(self):
        result = self.client.get(self.path).raise_for_status()
        return Slot(result.headers["ETag"], result.json()["release"])

    def install(self, expected, desired, operation):
        self.client.put(
            self.path,
            headers={"If-Match": expected.version, "Idempotency-Key": operation},
            json={"release": desired},
        ).raise_for_status()

    def healthy(self, release):
        health = self.client.get(self.path + "/health").raise_for_status().json()
        if (
            health["operation"] != release.get("operation", "empty")
            or type(health["healthy"]) is not bool
        ):
            raise Conflict("Waiting for a matching enterprise health report")
        return health["healthy"]


def inspect_slot(provider):
    slot = provider.read()
    if not isinstance(slot.version, str) or not slot.version or not isinstance(slot.release, dict):
        raise Conflict("Unrecognized deployment state")
    if slot.release:
        value = slot.release
        if not (
            set(value) == {"operation", "files", "artifact"}
            and isinstance(value["operation"], str)
            and value["operation"]
            and isinstance(value["files"], dict)
            and value["artifact"] == fingerprint(value["files"])
        ):
            raise Conflict("Cannot identify previous release")
    return slot


def reconcile(provider, pending, desired, *, can_install):
    """Recover lost responses by reading the destination. Never overwrite a third release."""
    before = Slot(**pending["before"])
    current = inspect_slot(provider)
    operation = desired["operation"]
    if current == before:
        if not can_install:
            raise Conflict("Approval expired before installation")
        if before.release and not provider.healthy(before.release):
            raise Conflict("Previous release is unhealthy. Recover the destination first.")
        provider.install(before, desired, operation)
        current = inspect_slot(provider)
    if current.release == desired:
        if provider.healthy(desired) and inspect_slot(provider) == current:
            return "healthy"
        provider.install(current, before.release, operation + "-rollback")
        current = inspect_slot(provider)
    if current.release != before.release or current.version == before.version:
        raise Conflict("Unknown destination receipt. Reconcile without overwriting it.")
    if not provider.healthy(before.release) or inspect_slot(provider) != current:
        raise Conflict("Rollback health unconfirmed. Inspect the target before retrying.")
    return "rolled_back"
