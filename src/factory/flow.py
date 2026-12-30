"""Each node commits its next step. The local ledger owns leases, review and recovery."""

import os
import subprocess
import time
from typing import Literal, TypedDict

# Avoid implicit telemetry callbacks in the offline profile.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

from langgraph.graph import END, START, StateGraph

from . import agents, gates, sandbox, workspace
from .budget import STEPS, Busy
from .store import Conflict, new_id

Step = Literal[
    "intake",
    "draft_spec",
    "plan",
    "draft_plan",
    "engineer",
    "commit",
    "platform",
    "scan",
    "qa",
    "negative",
    "verify",
    "review",
]


class Checkpoint(TypedDict):
    """Fields every run persists before any agent is dispatched."""

    id: str
    project: str
    mode: agents.Mode
    model: agents.Model
    request: str
    target: Literal["local"]
    phase: str
    next: Step | None
    documents: dict[str, str]
    approvals: dict[str, str]
    boundary: str
    memory: list[dict]
    roles: list[dict]
    active_ms: int
    repairs: int


class State(TypedDict):
    run: Checkpoint


def quote(text):
    return "\n".join("    " + line for line in text.splitlines())


class Factory:
    def __init__(self, store):
        self.store = store

    def submit(self, request: agents.Request, *, previous=None):
        run: Checkpoint = {
            **request.model_dump(),
            "id": new_id(),
            "phase": "queued",
            "next": "intake",
            "roles": [],
            "target": "local",
            "documents": {},
            "approvals": {},
            "boundary": agents.BOUNDARY,
            "repairs": 0,
            "active_ms": 0,
            "memory": [],
        }
        self.store.create(run, previous)
        return run

    def revise(self, rid, revision, answer):
        current = self.store.get(rid)
        if not answer.strip():
            raise Conflict("Describe the clarification first")
        revised = current["request"] + "\n\nOwner clarification\n" + answer.strip()
        if len(revised) > 1200:
            raise Conflict("Keep the request and clarifications within 1,200 characters")
        request = agents.Request(
            project=current["project"],
            model=current["model"],
            mode=current["mode"],
            request=revised,
        )
        return self.submit(request, previous=(rid, revision))

    def approve(self, rid, revision):
        run = self.store.get(rid)
        self._check(run)
        if (
            run["phase"] not in ("spec", "plan")
            or workspace.revision(run, run["phase"]) != revision
        ):
            raise Conflict("Approval does not match the current work item")
        if run["phase"] == "plan" and (
            run["mode"] not in ("build", "end-to-end") or not run["compatible"]
        ):
            raise Conflict("Build is limited to the manual synthetic document export")
        if run["phase"] == "spec" and run["mode"] == "specify":
            raise Conflict("Requested stopping point reached. Start a plan or build to proceed.")
        return self.store.approve(rid, revision)

    def _check(self, run):
        with self.store.tx() as sql:
            self.store.validate(sql, run)
        if run["target"] != "local":
            raise Conflict("Only the local target is supported")
        if run["next"] in ("plan", "draft_plan") and "spec" not in run["approvals"]:
            raise Conflict("Missing specification approval")
        if run["next"] not in ("intake", "draft_spec", "plan", "draft_plan", None) and set(
            run["approvals"]
        ) != {
            "spec",
            "plan",
        }:
            raise Conflict("Missing approval")

    def _handoff(self, run, phase):
        # The previous node durably saved the model response before projecting any files.
        work = {**run, "documents": {**run["documents"], **run.get("draft", {})}}
        workspace.project_files(self.store, work)
        run["documents"] = work["documents"]
        run.pop("draft", None)
        run["revision"] = workspace.revision(run, phase)
        run["phase"] = phase

    def draft_spec(self, run):
        return self._handoff(run, "spec")

    def draft_plan(self, run):
        return self._handoff(run, "plan")

    def intake(self, run):
        run["memory"] = self.store.recall(run["project"])
        result = agents.invoke(
            self.store,
            run,
            "orchestrator",
            {
                "request": run["request"],
                "existing_service": "Tenant-scoped manual CSV with up to 10,000 rows containing id and status. The existing selector is missing tenant verification.",
                "prior_project_rules": [r["rule"] for r in run["memory"][:3]],
            },
        )
        run["compatible"] = result.compatible and "schedul" not in run["request"].lower()
        run["question"] = result.question
        if run["mode"] in {"investigate", "maintain", "review"}:
            run["phase"] = "advisory"
            return None
        docs = {}
        docs["intent"] = (
            "# Request\n\n"
            + quote(run["request"])
            + "\n\n## Clarification\n\n"
            + quote(result.question)
            + "\n"
        )
        sources = (
            "\n".join(f"- {r['source']} · {r['revision']}" for r in run["memory"])
            or "No approved history."
        )
        scope = (
            "Manual document export only. Approval accepts these sample defaults. "
            "Use a new request to revise scope, recipients or retention."
            if run["compatible"]
            else "Outside the executable sample. Resolve the new scope before implementing."
        )
        docs["spec"] = (
            f"# Specification\n\n{quote(result.summary)}\n\n{scope}\n\n"
            f"## Required boundary\n\n{run['boundary']}\n\n"
            "## Confirm before building\n\nWho can request and download the data? Which fields, "
            "volume and lifetime are acceptable? Can this run locally without external services? "
            "Who owns rollback and maintenance? Approval accepts only the synthetic defaults below.\n\n"
            "## Acceptance\n\n"
            "1. Only job ID and status. Hide every other tenant's jobs.\n"
            "2. Deny revoked access. Retry without duplicate publication.\n"
            "3. Expire after 15 minutes. Never publish a partial file over 10,000 rows.\n\n"
            "## Data flow and risk\n\nAuthorized request → private tenant job → temporary CSV. "
            "Recheck membership on status and download. A stale grant risks cross-tenant disclosure.\n\n"
            "## Recovery\n\nDisable downloads and restore the previous revision on a boundary failure.\n\n"
            f"## Approved project sources\n\n{sources}\n\n## Question\n\n{quote(result.question)}\n"
        )
        run["draft"] = docs
        return "draft_spec"

    def plan(self, run):
        result = agents.invoke(self.store, run, "architect", {"spec": run["documents"]["spec"]})
        run["draft"] = {}
        run["draft"]["plan"] = (
            "# Implementation plan\n\n"
            + quote(result.summary)
            + "\n\n## Authorized scope\n\nOnly the local synthetic sample. Modify selector.py, "
            "inspect demo.yaml and run the protected verification harness in isolation. "
            "Test a known failure first. Stop at review. No external publication or promotion.\n"
        )
        return "draft_plan"

    def engineer(self, run):
        context = {"requirement": run["boundary"], "last_failure": run.get("failure", "")}
        feedback = run.get("feedback")
        if feedback:
            context["review_feedback"] = feedback
        response = agents.invoke(self.store, run, "engineer", context)
        filters = response.filters
        if feedback and set(filters) == {"tenant", "complete"}:
            # Honor the selected evaluation order without accepting free-form code.
            filters = sorted(filters, key=lambda name: name != feedback["first"])
        code = sandbox.selector(filters)
        if code == run.get("failed_code"):
            raise Conflict("Identical failed proposal. Human review required.")
        run["proposal"] = code
        return "commit"

    def commit(self, run):
        run["git"] = workspace.feature(self.store, run)
        run["code"] = run.pop("proposal")
        self.invalidate(run)
        return "platform" if "failure" not in run else "scan"

    @staticmethod
    def invalidate(run):
        for name in ("scans", "proof", "negative", "policy"):
            run.pop(name, None)

    def require_current_evidence(self, run):
        workspace.check_candidate(self.store, run)
        if not gates.current(run["code"], run.get("scans", {})):
            self.invalidate(run)
            run["next"] = "scan"
            raise Conflict("Verification inputs changed or expired. Resume to scan again.")

    def platform(self, run):
        agents.invoke(
            self.store, run, "platform", {"manifest": (sandbox.ASSETS / "demo.yaml").read_text()}
        )
        return "scan"

    def scan(self, run):
        workspace.check_candidate(self.store, run)
        self.invalidate(run)
        run["scans"] = gates.scan(run["code"])
        if not gates.current(run["code"], run["scans"]):
            raise Conflict(
                "Checkov or Trivy blocked verification. Review the evidence and database."
            )
        return "qa"

    def qa(self, run):
        agents.invoke(self.store, run, "qa", {"requirement": run["boundary"]})
        return "negative"

    def negative(self, run):
        run["negative"] = sandbox.verify(sandbox.selector(["complete"]))
        if run["negative"]["passed"]:
            raise Conflict("The independent test missed the seeded defect")
        return "verify"

    def verify(self, run):
        if run["negative"]["passed"] is not False:
            raise Conflict("Missing negative control")
        run["proof"] = sandbox.verify(run["code"])
        if not run["proof"]["passed"]:
            return self.repair(run)
        return "review"

    def repair(self, run):
        run["failed_code"] = run["code"]
        if run["repairs"] >= self.store.allowance(run, "engineer")["limits"]["repairs"]:
            run["blocked_role"] = "engineer"
            raise Conflict("Repair limit reached")
        run["failure"] = (
            "Candidate failed independent verification. Check tenant AND complete status."
        )
        run["repairs"] += 1
        return "engineer"

    def review(self, run):
        reviewer = agents.invoke(
            self.store,
            run,
            "reviewer",
            {
                "requirement": run["boundary"],
                "selector": run["code"],
                "approved_scope": run["boundary"],
                "changed_files": list(workspace.documents(run)) + ["selector.py"],
                "negative_control_blocked": not run["negative"]["passed"],
                "security": {"checkov": run["scans"]["checkov"], "trivy": run["scans"]["trivy"]},
                "passed": run["proof"]["passed"],
            },
        )
        if not reviewer.acceptable:
            return self.repair(run)
        self._check(run)
        self.require_current_evidence(run)
        decision = {
            "action": "prepare_review",
            "target": "local",
            "approved": True,
            "tests": run["proof"]["passed"],
            "checkov": run["scans"]["checkov"],
            "trivy": run["scans"]["trivy"],
            "review": reviewer.acceptable,
        }
        run["policy"] = gates.authorize(decision)
        if not run["policy"]:
            run["next"] = "scan"
            raise Conflict("Local review blocked. Inspect scanners, database freshness and OPA.")
        self.require_current_evidence(run)
        run["phase"] = "fixture_verified" if run["model"] == "fixture" else "review_ready"
        return None

    def work(self, rid):
        run, lease = self.store.claim(rid)
        if not lease:
            return run
        run.pop("error", None)
        start = time.monotonic()
        previous = run["active_ms"]

        def tick():
            run["active_ms"] = previous + round(1000 * (time.monotonic() - start))

        def route(state):
            return state["run"]["next"] or END

        roles = STEPS

        def wrap(name):
            def execute(state):
                live = state["run"]
                live["blocked_role"] = roles[name]
                self._check(live)
                tick()
                if name in {"qa", "negative", "verify", "review"}:
                    self.require_current_evidence(live)
                self.store.enforce(live, roles[name], lease)
                following = getattr(self, name)(live)
                tick()
                # Persist the next safe entry point, including operations already committed to Git.
                if following is not None:
                    live["next"] = following
                self.store.enforce(live, roles[name], lease)
                live["next"] = following
                live.pop("blocked_role", None)
                try:
                    self.store.checkpoint(live, lease, name, finished=following is None)
                except Conflict:
                    live["next"] = name
                    raise
                return {"run": live}

            return execute

        graph = StateGraph(State)
        for name in roles:
            graph.add_node(name, wrap(name))
            graph.add_conditional_edges(name, route)
        graph.add_conditional_edges(START, route)
        try:
            graph.compile().invoke({"run": run}, config={"recursion_limit": 40})
        except (OSError, ValueError, RuntimeError, Conflict, subprocess.SubprocessError) as error:
            tick()
            run["phase"] = "waiting" if isinstance(error, Busy) else "paused"
            if run.get("policy"):
                run.pop("policy")
            run["error"] = (
                str(error)
                if isinstance(error, Conflict)
                else f"Blocked at {run['next']} ({type(error).__name__})"
            )
            self.store.checkpoint(run, lease, run["phase"], finished=True)
        return run
