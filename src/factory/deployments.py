"""Versioned release slots. Credentials belong to the operator's injected clients."""

import json
import re
import time
from dataclasses import asdict, dataclass
from typing import Literal, NotRequired, Protocol, TypedDict

import httpx
from pydantic import BaseModel, ConfigDict, Field

from . import sandbox, workspace
from .store import Conflict, fingerprint


class Destination(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["local", "kubernetes", "enterprise"] = "local"
    account: str = Field(pattern=r"^[a-z][a-z0-9-]{0,60}[a-z0-9]$")


class Release(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: str = Field(min_length=1)
    artifact: str
    files: dict[str, str]


def release(operation, files):
    return Release(operation=operation, artifact=fingerprint(files), files=files).model_dump()


@dataclass(frozen=True)
class Slot:
    version: str
    release: dict
    operation: str = "empty"


class SavedSlot(TypedDict):
    version: str
    release: dict
    operation: str


class PendingDeployment(TypedDict):
    action: str
    revision: str
    expires: int
    policy: str
    before: SavedSlot
    release: dict
    failed: NotRequired[SavedSlot]
    observation: NotRequired[dict]


class Provider(Protocol):
    def read(self) -> Slot: ...
    def install(self, expected: Slot, desired: dict, operation: str) -> None: ...
    def healthy(self, slot: Slot) -> bool: ...


class Local:
    """Store data only. A local deployment never imports the application."""

    def __init__(self, sql, project, account):
        self.sql, self.key = sql, project + "/" + account

    def read(self):
        value = self.sql(
            "SELECT version,body,operation FROM environments WHERE slot=?", (self.key,)
        ).first()
        return Slot(str(value[0]), json.loads(value[1]), value[2]) if value else Slot("0", {})

    def install(self, expected, desired, operation):
        if self.read() != expected:
            raise Conflict("Destination changed. Refresh the review.")
        self.sql(
            "INSERT OR REPLACE INTO environments VALUES(?,?,?,?)",
            (self.key, int(expected.version) + 1, json.dumps(desired), operation),
        )

    def healthy(self, slot):
        if self.read() != slot:
            return False
        release = slot.release
        if not release:
            return True
        files = release["files"]
        return release["artifact"] == fingerprint(files) and any(
            files == {**workspace.seed(), "selector.py": sandbox.selector(order)}
            for order in workspace.FILTER_ORDERS
        )


class Kubernetes:
    """Dedicated ConfigMap with the last mutation receipt and a separate health reporter."""

    def __init__(self, client: httpx.Client, project, account):
        self.client = client
        self.path = f"/api/v1/namespaces/{account}/configmaps/{project}"

    def read(self):
        obj = self.client.get(self.path).raise_for_status().json()
        data = obj["data"]
        return Slot(
            obj["metadata"]["resourceVersion"],
            json.loads(data["release"]),
            data["factoryOperation"],
        )

    def install(self, expected, desired, operation):
        self.client.patch(
            self.path,
            headers={"Content-Type": "application/merge-patch+json"},
            json={
                "metadata": {"resourceVersion": expected.version},
                "data": {
                    "release": json.dumps(desired, sort_keys=True),
                    "factoryOperation": operation,
                },
            },
        ).raise_for_status()

    def healthy(self, slot):
        data = self.client.get(self.path + "-health").raise_for_status().json()["data"]
        if data["operation"] != slot.operation or data["ready"] not in (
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
        data = result.json()
        version = result.headers["ETag"]
        if not re.fullmatch(r'"[!#-~]+"', version):
            raise Conflict("Expected one strong version ETag")
        return Slot(version, data["release"], data["operation"])

    def install(self, expected, desired, operation):
        self.client.put(
            self.path,
            headers={"If-Match": expected.version, "Idempotency-Key": operation},
            json={"release": desired},
        ).raise_for_status()

    def healthy(self, slot):
        health = self.client.get(self.path + "/health").raise_for_status().json()
        if health["operation"] != slot.operation or type(health["healthy"]) is not bool:
            raise Conflict("Waiting for a matching enterprise health report")
        return health["healthy"]


def inspect_slot(provider):
    slot = provider.read()
    if (
        not isinstance(slot.version, str)
        or not slot.version
        or not isinstance(slot.release, dict)
        or not isinstance(slot.operation, str)
        or not slot.operation
    ):
        raise Conflict("Unrecognized deployment state")
    restored = re.fullmatch(r"[a-f0-9]{64}-rollback", slot.operation)
    expected = slot.release.get("operation") if slot.release else "empty"
    if (slot.release and expected == "empty") or (not restored and slot.operation != expected):
        raise Conflict("Unknown deployment receipt")
    if slot.release:
        value = Release.model_validate(slot.release)
        if value.artifact != fingerprint(value.files):
            raise Conflict("Cannot identify previous release")
    return slot


def checked_health(provider, slot):
    verdict = provider.healthy(slot)
    if type(verdict) is not bool:
        raise Conflict("Waiting for a valid health report")
    return verdict


def reconcile(provider, pending: PendingDeployment, desired, *, guard):
    """Recover lost responses by reading the destination. Never overwrite a third release."""
    before = Slot(**pending["before"])
    current = inspect_slot(provider)
    operation = desired["operation"]
    if "observation" in pending:
        observed = pending["observation"]
        payload = before.release if "failed" in pending else desired
        if (
            current.version != observed["version"]
            or current.operation != observed["operation"]
            or current.release != payload
        ):
            raise Conflict("Unknown revision. Observed installation changed before retry.")
    if "failed" in pending:
        # A recorded failure is final, even if the failed release later reports healthy.
        failed = Slot(**pending["failed"])
        rollback = operation + "-rollback"
        if current == failed:
            guard()
            provider.install(failed, before.release, rollback)
            current = inspect_slot(provider)
        if (
            current.operation != rollback
            or current.release != before.release
            or current.version in {before.version, failed.version}
        ):
            raise Conflict("Unknown rollback receipt. Reconcile without overwriting it.")
        if not checked_health(provider, current):
            raise Conflict("Rollback health unconfirmed. Inspect the target before retrying.")
        pending["observation"] = observation(current)
        return "rolled_back"
    if current == before:
        if before.operation != "empty" and not checked_health(provider, before):
            raise Conflict("Previous release is unhealthy. Recover the destination first.")
        guard()
        provider.install(before, desired, operation)
        current = inspect_slot(provider)
    if (
        current.release != desired
        or current.operation != operation
        or current.version == before.version
    ):
        raise Conflict("Unknown destination receipt. Reconcile without overwriting it.")
    if not checked_health(provider, current):
        pending.pop("observation", None)
        pending["failed"] = asdict(current)
        return "rollback_required"
    # Pin the health-checked revision before the coordinator's final read can fail.
    pending["observation"] = observation(current)
    return "healthy"


def observation(slot):
    return {
        "version": slot.version,
        "operation": slot.operation,
        "healthy": True,
        "ts": int(time.time()),
    }
