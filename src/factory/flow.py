"""Each node commits its next step. The local ledger owns leases, review and recovery."""

import os
import subprocess
import time
from typing import TypedDict

# Avoid implicit telemetry callbacks in the offline profile.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

from langgraph.graph import END, START, StateGraph

from . import agents, gates, sandbox, workspace
from .store import Conflict, new_id


class State(TypedDict):
    run: dict


def quote(text):
    return "\n".join("    " + line for line in text.splitlines())


class Factory:
    def __init__(self, store):
        self.store = store

    def submit(self, request: agents.Request):
        run = {
            **request.model_dump(),
            "id": new_id(),
            "phase": "queued",
            "next": "intake",
            "roles": [],
            "documents": {},
            "approvals": {},
            "boundary": agents.BOUNDARY,
            "repairs": 0,
            "active_ms": 0,
            "memory": [],
        }
        self.store.create(run)
        return run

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
        if run["memory"]:
            active = {rule["id"] for rule in self.store.recall(run["project"])}
            if not all(rule["id"] in active for rule in run["memory"]):
                raise Conflict("A source was retired or expired. Replan with fresh context.")
        if run["documents"]:
            workspace.check_files(self.store, run)
        for phase, digest in run["approvals"].items():
            if workspace.revision(run, phase) != digest:
                raise Conflict("Stale work item")
        if run["next"] == "plan" and "spec" not in run["approvals"]:
            raise Conflict("Missing specification approval")
        if run["next"] not in ("intake", "plan", None) and set(run["approvals"]) != {
            "spec",
            "plan",
        }:
            raise Conflict("Missing approval")

    def _handoff(self, run, phase):
        run["revision"] = workspace.revision(run, phase)
        run["phase"] = phase
        workspace.project_files(self.store, run)

    def intake(self, run):
        run["memory"] = self.store.recall(run["project"])
        result = agents.invoke(
            self.store,
            run,
            "orchestrator",
            {
                "request": run["request"],
                "prior_project_rules": [r["rule"] for r in run["memory"][:3]],
            },
        )
        run["compatible"] = result.compatible and "schedul" not in run["request"].lower()
        run["question"] = result.question
        if run["mode"] in {"investigate", "maintain", "review"}:
            run["phase"] = "advisory"
            return None
        docs = run["documents"]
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
            f"## Required boundary\n\n{run['boundary']}\n\n## Acceptance\n\n"
            "1. Only job ID and status. Hide every other tenant's jobs.\n"
            "2. Deny revoked access. Retry without duplicate publication.\n"
            "3. Expire after 15 minutes. Never publish a partial file over 10,000 rows.\n\n"
            "## Recovery\n\nDisable downloads and restore the previous revision on a boundary failure.\n\n"
            f"## Approved project sources\n\n{sources}\n\n## Question\n\n{quote(result.question)}\n"
        )
        return self._handoff(run, "spec")

    def plan(self, run):
        result = agents.invoke(self.store, run, "architect", {"spec": run["documents"]["spec"]})
        run["documents"]["plan"] = (
            "# Implementation plan\n\n"
            + quote(result.summary)
            + "\n\n## Authorized scope\n\nOnly the local synthetic sample. Modify selector.py, "
            "inspect demo.yaml and run the protected verification harness in isolation. "
            "Test a known failure first. Stop at review. No external publication or promotion.\n"
        )
        return self._handoff(run, "plan")

    def engineer(self, run):
        context = {"requirement": run["boundary"], "last_failure": run.get("failure", "")}
        response = agents.invoke(self.store, run, "engineer", context)
        code = sandbox.selector(response.filters)
        if code == run.get("code"):
            raise Conflict("Identical failed proposal. Human review required.")
        run["code"] = code
        run["git"] = workspace.feature(self.store, run)
        run.pop("proof", None)
        return "platform" if "scans" not in run else "scan"

    def platform(self, run):
        agents.invoke(
            self.store, run, "platform", {"manifest": (sandbox.ASSETS / "demo.yaml").read_text()}
        )
        return "scan"

    def scan(self, run):
        workspace.check_candidate(self.store, run, require_scan=False)
        run["scans"] = gates.scan(run["code"])
        return "qa"

    def qa(self, run):
        if "negative" not in run:
            agents.invoke(self.store, run, "qa", {"requirement": run["boundary"]})
            run["negative"] = sandbox.verify(sandbox.selector(["complete"]))
        if run["negative"]["passed"]:
            raise Conflict("The independent test missed the seeded defect")
        run["proof"] = sandbox.verify(run["code"])
        if not run["proof"]["passed"]:
            return self.repair(run)
        return "review"

    def repair(self, run):
        if run["repairs"] >= self.store.config()["limits"]["repairs"]:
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
                "passed": run["proof"]["passed"],
            },
        )
        if not reviewer.acceptable:
            return self.repair(run)
        self._check(run)
        workspace.check_candidate(self.store, run)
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
        run["phase"] = "fixture_verified" if run["model"] == "fixture" else "review_ready"
        return None

    def work(self, rid):
        run, lease = self.store.claim(rid)
        run.pop("error", None)
        start = time.monotonic()
        previous = run["active_ms"]

        def tick():
            run["active_ms"] = previous + round(1000 * (time.monotonic() - start))

        def route(state):
            return state["run"]["next"] or END

        def wrap(name):
            def execute(state):
                live = state["run"]
                self._check(live)
                tick()
                if run["active_ms"] >= self.store.config()["limits"]["seconds"] * 1000:
                    raise Conflict("Active time budget reached")
                live["next"] = getattr(self, name)(live)
                tick()
                self.store.checkpoint(live, lease, name, finished=live["next"] is None)
                return {"run": live}

            return execute

        graph = StateGraph(State)
        for name in ("intake", "plan", "engineer", "platform", "scan", "qa", "review"):
            graph.add_node(name, wrap(name))
            graph.add_conditional_edges(name, route)
        graph.add_conditional_edges(START, route)
        try:
            graph.compile().invoke({"run": run}, config={"recursion_limit": 40})
        except (OSError, ValueError, RuntimeError, Conflict, subprocess.SubprocessError) as error:
            tick()
            run["phase"] = "paused"
            run["error"] = (
                str(error)
                if isinstance(error, Conflict)
                else f"Blocked at {run['next']} ({type(error).__name__})"
            )
            self.store.checkpoint(run, lease, "paused", finished=True)
        return run
