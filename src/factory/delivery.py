"""Human decisions after the independent model review. Never dispatched by a model."""

import json
import subprocess
import time
from dataclasses import asdict
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from . import delivery_config as config
from . import deployments, gates, repository, sandbox, workspace
from .budget import profile, read_limits
from .flow import Factory
from .github_app import submit_on_github
from .store import Conflict, fingerprint

READY = {"review_ready", "fixture_verified"}
PROMOTIONS = {"merged": "dev", "dev_healthy": "stage", "stage_healthy": "prod"}
FINISHED = {"prod_healthy", "rolled_back"}
REMOTE_PR = {"publish", "confirm"}
ERRORS = (
    OSError,
    subprocess.SubprocessError,
    httpx.HTTPError,
    ValueError,
    KeyError,
    TypeError,
    IndexError,
)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal[
        "approve",
        "changes",
        "reject",
        "publish",
        "merge",
        "confirm",
        "dev",
        "stage",
        "prod",
        "lesson",
    ]
    revision: str = Field(pattern="^[0-9a-f]{64}$")
    reason: str = Field(default="", max_length=500)


def artifact_files(run):
    return {**workspace.seed(), "selector.py": run["code"]}


def review_evidence(run):
    fields = (
        "id",
        "project",
        "model",
        "approvals",
        "git",
        "proof",
        "negative",
        "policy",
        "scans",
    )
    return fingerprint({name: run.get(name) for name in fields})


def review_snapshot(run):
    """Bind dashboard controls to the evidence rendered by a separate detail request."""
    return fingerprint([review_evidence(run), run["phase"], run.get("delivery"), run.get("code")])


def next_actions(run, settings):
    phase = run["phase"]
    record = run.get("delivery", {})
    if record.get("pending"):
        return [record["pending"]["action"]]
    if phase in READY:
        return ["approve", "changes", "reject"]
    if phase == "approved":
        return ["publish"]
    if phase == "pr_open":
        return ["confirm" if settings.github else "merge"]
    if phase in PROMOTIONS:
        return [PROMOTIONS[phase]]
    if phase in FINISHED and not record.get("lesson"):
        return ["lesson"]
    return []


def validate_candidate(store, sql, run):
    store.validate(sql, run)
    if not (
        run["target"] == "local"
        and set(run["approvals"]) == {"spec", "plan"}
        and run.get("policy") is True
        and run["negative"]["passed"] is False
        and run["proof"]["passed"] is True
        and run["scans"]["trivy"] is True
        and run["scans"]["checkov"] is True
        and run.get("next") is None
    ):
        raise Conflict("Missing verification or approval")
    workspace.check_candidate(store, run)
    if not gates.current(run["code"], run["scans"]):
        raise Conflict("Verification expired or inputs changed. Rebuild before delivery.")


def request_changes(sql, run, reason):
    cap = read_limits(sql, profile(run, "engineer"))["limits"]["repairs"]
    if run["repairs"] >= cap:
        raise Conflict("Repair limit reached. Start a new request.")
    first = other_filter(run)
    run.update(
        feedback={"reason": reason, "first": first},
        failed_code=run["code"],
        repairs=run["repairs"] + 1,
        next="engineer",
        phase="building",
    )
    run.pop("failure", None)
    Factory.invalidate(run)


def check_authority(store, sql, run, settings, authorization, *, recovery=False):
    """Every write needs the approved profile, policy, actor and unexpired decision."""
    if (
        settings != config.load_profile(store, run["project"])
        or authorization["policy"] != config.policy_id()
    ):
        raise Conflict("Policy or destination changed during authorization")
    if not recovery:
        store.check_sources(sql, run)
    config.check_operator(sql)
    if time.time() >= authorization["expires"]:
        raise Conflict("Delivery approval expired. Inspect the destination and retry.")


def other_filter(run):
    for first, second in workspace.FILTER_ORDERS:
        if run["code"] == sandbox.selector([first, second]):
            return second
    raise Conflict("Expected the verified tenant and completion filters")


def save(store, sql, run, kind, detail):
    sql(
        "UPDATE runs SET body=?,phase=?,updated=? WHERE id=?",
        (json.dumps(run), run["phase"], int(time.time()), run["id"]),
    )
    store.event(sql, run["id"], kind, detail)


def record_lesson(sql, run, revision):
    record = run["delivery"]
    last = record["receipts"][-1]
    expected = "rolled_back" if run["phase"] == "rolled_back" else "healthy"
    if (
        last["artifact"] != record["artifact"]
        or last["outcome"] != expected
        or (expected == "healthy" and last["stage"] != "prod")
        or not record.get("proposal")
    ):
        raise Conflict("No verified outcome for this lesson")
    uid = fingerprint([run["id"], revision, "lesson"])[:24]
    sql(
        "INSERT INTO decisions VALUES (?,?,?,?,?,1,?)",
        (
            uid,
            run["project"],
            run["id"],
            revision,
            record["proposal"],
            int(time.time()) + 365 * 86400,
        ),
    )
    record["lesson"] = uid


class Delivery:
    def __init__(self, store, providers=None):
        self.store = store
        # Remote clients can only be supplied by trusted application bootstrap code.
        self.providers = providers or {}

    def provider(self, sql, run, dest):
        if dest.provider == "local":
            return deployments.Local(sql, run["project"], dest.account)
        if run["model"] == "fixture":
            raise Conflict("Scripted runs must use local destinations")
        factory = self.providers.get((dest.provider, dest.account))
        if not factory:
            raise Conflict("Install a trusted client for the configured destination")
        return factory(run["project"], dest.account)

    def _view(self, sql, run, settings):
        actions = next_actions(run, settings)
        if not actions:
            return {"actions": {}}
        record = run.get("delivery", {})
        if settings.github and run["model"] == "fixture":
            if run["phase"] not in READY or record.get("pending"):
                raise Conflict("Scripted runs cannot publish to GitHub")
            actions = ["changes", "reject"]
        if (
            run["phase"] in READY
            or run["phase"] == "approved"
            or (run["phase"] == "pr_open" and not settings.github)
        ):
            source = repository.Repository.resolve(self.store, run, settings.application).identity()
        else:
            source = record["source"]
        use_receipt = (
            record.get("pending", {}).get("action") in config.STAGES or run["phase"] in FINISHED
        )
        artifact = record["artifact"] if use_receipt else fingerprint(artifact_files(run))
        evidence = review_evidence(run)
        policy = config.policy_id()
        binding = fingerprint(
            [artifact, evidence, source, settings.model_dump(mode="json"), policy]
        )
        if record.get("binding", binding) != binding:
            raise Conflict(
                "Reviewed source, evidence or target changed. Rebuild for a new approval."
            )
        expires = (int(time.time()) // 3600 + 1) * 3600
        previous = None
        action = actions[0]
        if action in config.STAGES and not record.get("pending"):
            provider = self.provider(sql, run, settings.destinations[action])
            previous = asdict(deployments.inspect_slot(provider))
        state = fingerprint([binding, run["phase"], record, previous, expires])
        return {
            "actions": {name: fingerprint([state, name]) for name in actions},
            "artifact": artifact,
            "source": source,
            "binding": binding,
            "policy": policy,
            "expires": expires,
            "github": settings.github.repository if settings.github else None,
            "destinations": settings.model_dump()["destinations"],
            "change_first": other_filter(run) if "changes" in actions else None,
            "reconcile": bool(record.get("pending")),
            "previous": previous,
        }

    def view(self, rid):
        try:
            with self.store.read_only() as sql:
                config.check_operator(sql)
                run = self.store.read(sql, rid)
                view = self._view(sql, run, config.load_profile(self.store, run["project"]))
                view.pop("previous", None)
                view["review_snapshot"] = review_snapshot(run)
                return view
        except ERRORS as exc:
            raise Conflict(
                "Cannot verify delivery inputs. Check repository and destination access."
            ) from exc

    def decide(self, rid, decision: Decision, *, cli=False):
        action = decision.action
        if action in REMOTE_PR and not cli:
            raise Conflict("Use the owner CLI for GitHub operations")
        if action in {"changes", "reject"} and not decision.reason:
            raise Conflict("Explain the change or rejection")
        try:
            with self.store.tx() as sql:
                user = config.check_operator(sql)
                run = self.store.read(sql, rid)
                settings = config.load_profile(self.store, run["project"])
                view = self._view(sql, run, settings)
                if decision.revision != view["actions"].get(action):
                    raise Conflict("Stale or invalid action. Refresh the review.")
                pending = run.get("delivery", {}).get("pending", {})
                provider = settings.destinations.get(action)
                kind = (
                    provider.provider
                    if provider
                    else ("github" if action in REMOTE_PR else "local")
                )
                config.authorize(run, "rollback" if "failed" in pending else action, kind)
                inspecting = bool(pending) and action in config.STAGES
                if action != "lesson" and not inspecting:
                    validate_candidate(self.store, sql, run)
                check_authority(self.store, sql, run, settings, view, recovery=inspecting)
                record = run.setdefault("delivery", {"decisions": [], "receipts": []})
                record["decisions"].append(
                    {
                        **decision.model_dump(),
                        "actor": user,
                        "ts": int(time.time()),
                        "expires": view["expires"],
                        "head": run["git"]["head"],
                        "artifact": view["artifact"],
                        "binding": view["binding"],
                        "policy": view["policy"],
                        "source": view["source"],
                        "github": view["github"],
                        "destinations": view["destinations"],
                    }
                )
                if record.get("pending"):
                    # Renew authorization, retaining the original operation key and prior state.
                    record["pending"]["expires"] = view["expires"]
                else:
                    self._begin(sql, run, view, decision)
                save(self.store, sql, run, "decision " + action, decision.revision)
                pending = record.get("pending")
            if pending:
                outcome = self._finish(rid, pending["revision"])
                if outcome == "rollback_required":
                    # Commit the observed failure before issuing any compensating write.
                    outcome = self._finish(rid, pending["revision"])
                if outcome == "held":
                    raise Conflict(
                        "Final verification blocked promotion. Inspect the recorded destination state before retrying."
                    )
            if action == "changes":
                return Factory(self.store).work(rid)
            return self.store.get(rid)
        except ERRORS as exc:
            raise Conflict(
                "Delivery incomplete. Inspect the decision and reconcile any pending operation."
            ) from exc

    def _begin(self, sql, run, view, decision):
        record = run["delivery"]
        action = decision.action
        if action == "changes":
            request_changes(sql, run, decision.reason)
        elif action == "reject":
            run["phase"] = "rejected"
        elif action == "lesson":
            record_lesson(sql, run, decision.revision)
        else:
            if action == "approve":
                record.update(
                    {
                        key: view[key]
                        for key in ("source", "artifact", "binding", "github", "destinations")
                    }
                )
            record["pending"] = {
                "action": action,
                "revision": decision.revision,
                "expires": view["expires"],
                "before": view["previous"],
                "policy": view["policy"],
            }
            if action in config.STAGES:
                release = deployments.release(decision.revision, artifact_files(run))
                if release["artifact"] != record["artifact"]:
                    raise Conflict("Artifact has changed")
                record["pending"]["release"] = release

    def _finish(self, rid, revision):
        # The single-use intent is durable before any destination write. Reentry reads receipts.
        with self.store.tx() as sql:
            config.check_operator(sql)
            run = self.store.read(sql, rid)
            record = run["delivery"]
            pending = record.get("pending")
            if not pending or pending["revision"] != revision:
                raise Conflict("This operation has already completed")
            settings = config.load_profile(self.store, run["project"])
            self._view(sql, run, settings)
            action = pending["action"]
            if "failed" in pending:
                dest = settings.destinations[action]
                config.authorize(run, "rollback", dest.provider)
            elif action not in config.STAGES:
                validate_candidate(self.store, sql, run)

            def checked_source():
                source = repository.Repository.resolve(self.store, run, settings.application)
                if source.identity() != record["source"]:
                    raise Conflict("Application source changed during preflight")
                return source

            def guard():
                source = None
                if "failed" not in pending:
                    if action in config.STAGES:
                        self._check_previous(sql, run, settings, pending["release"]["files"])
                        repository.verify_export(
                            self.store,
                            record["pr"],
                            run["code"],
                            state="open" if settings.github else "merged",
                        )
                    if action in {"approve", "merge", "publish"}:
                        source = checked_source()
                    validate_candidate(self.store, sql, run)
                check_authority(
                    self.store, sql, run, settings, pending, recovery="failed" in pending
                )
                return source

            if action == "approve":
                source = guard()
                record["pr"] = source.stage(self.store, run, revision, guard=guard)
                run["phase"] = "approved" if settings.github else "pr_open"
            elif action in config.STAGES:
                outcome = self._deploy(sql, run, settings, pending, guard)
                if outcome == "held":
                    operation = "restoration" if "failed" in pending else "installation"
                    save(self.store, sql, run, operation + " observed, promotion held", revision)
                    return outcome
                if outcome == "rollback_required":
                    save(self.store, sql, run, "rollback required", revision)
                    return "rollback_required"
            else:
                pr = record["pr"]
                if action == "merge":
                    repository.merge_local(self.store, pr, run["code"], guard=guard)
                    pr["merged"] = pr["head"]
                    run["phase"] = "merged"
                elif action == "publish":
                    pr["number"] = submit_on_github(self.store, run, settings.github, guard=guard)
                    run["phase"] = "pr_open"
                elif action == "confirm":
                    pr["merged"] = submit_on_github(
                        self.store, run, settings.github, guard=guard, confirm=True
                    )
                    run["phase"] = "merged"
            del record["pending"]
            save(self.store, sql, run, run["phase"], revision)

    def _deploy(self, sql, run, settings, pending: deployments.PendingDeployment, guard):
        record = run["delivery"]
        stage = pending["action"]
        dest = settings.destinations[stage]
        # The durable payload lets us inspect an unanswered write before any forward-only checks.
        release = pending["release"]
        if (
            release != deployments.release(pending["revision"], release["files"])
            or release["artifact"] != record["artifact"]
            or ("failed" in pending and pending["failed"]["release"] != release)
        ):
            raise Conflict("Unexpected pending release")
        provider = self.provider(sql, run, dest)
        result = deployments.reconcile(provider, pending, release, guard=guard)
        if result == "rollback_required":
            return result
        # Preserve the health-checked revision even if the final read fails or shows drift.
        observed = pending["observation"]
        expected = release if result == "healthy" else pending["before"]["release"]
        try:
            if result == "healthy":
                guard()
            if deployments.inspect_slot(provider) != deployments.Slot(
                observed["version"], expected, observed["operation"]
            ):
                return "held"
        except (Conflict, *ERRORS):
            return "held"
        self._receipt(run, pending, dest, result)

    def _check_previous(self, sql, run, settings, files):
        for earlier in run["delivery"]["receipts"]:
            previous = self.provider(sql, run, settings.destinations[earlier["stage"]])
            actual = deployments.inspect_slot(previous)
            if (
                actual.release != deployments.release(earlier["operation"], files)
                or actual.operation != earlier["operation"]
                or actual.version != earlier["version"]
                or not deployments.checked_health(previous, actual)
                or deployments.inspect_slot(previous) != actual
            ):
                raise Conflict("Previously verified deployment changed or became unhealthy")

    @staticmethod
    def _receipt(run, pending, dest, result):
        record = run["delivery"]
        stage = pending["action"]
        record["receipts"].append(
            {
                **dest.model_dump(),
                "stage": stage,
                "operation": pending["revision"],
                "receipt": pending["revision"] + ("-rollback" if result == "rolled_back" else ""),
                "version": pending["observation"]["version"],
                "artifact": record["artifact"],
                "outcome": result,
                "ts": int(time.time()),
            }
        )
        if result == "rolled_back":
            run["phase"] = "rolled_back"
            record["proposal"] = (
                f"Recheck {stage} health before promotion. A {dest.provider} rehearsal required rollback."
            )
        else:
            run["phase"] = stage + "_healthy"
            if stage == "prod":
                record["proposal"] = (
                    "Verify tenant isolation and completion before promoting the same tested export through each environment."
                )
