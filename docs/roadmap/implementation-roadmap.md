# Implementation roadmap

[Master specification](../specs/spec.md) · Approved delivery strategy

## One PR to get the factory running

Use one integration branch for the runnable local product. Keep the ten [milestone labels](release-milestones.md) as checkpoints. Group related work into reviewable commits. Put the specification, Apache 2.0 license, implementation, fixtures, runbooks, test evidence and corrections in the same PR. Avoid separate PRs for scaffolding, each agent, each milestone and review fixes.

| Order | Deliverable in the first branch | What an operator can prove |
| --- | --- | --- |
| 1 | Project standards, dependency lock, CLI, preflight, local API, scope enforcement, budget reservations and audit | An operator can check readiness and see why a denied action cannot run. The default external spend ceiling is zero. |
| 2 | Six roles, local model gateway, LangGraph, SQLite task leases, work item files and approval boundaries | Ask for a tenant report and inspect a real local model's proposed spec and plan. Pause before editing. |
| 3 | Isolated work, independent QA, local checks, bounded repairs and consolidated review evidence | A seeded defect fails a protected test. A corrected change must pass the same test. Hold generated execution if no sandbox qualifies. |
| 4 | Restart, durable decisions and recovery | Interrupt a worker, resume without duplicating the result and recall an approved rule in a fresh request without reusing approval. |
| 5 | Grafana overview, run inspection, agent metrics, guest controls and replay | A private visitor can replay the synthetic story and loses access on revocation. No network publication is implied. |

Start running the CLI locally at step 2. Keep the same branch open through the remaining local work. Show blocked or simulated steps explicitly. Do not make a working local installation depend on a merge.

A later combined change can add distributed providers, orchestration at scale, packaging and enterprise recovery evidence as one independently testable outcome. Split earlier only for a concrete reason such as a change that needs independent rollback or a separate permission boundary. Explain the trade-off first. Customer integration details stay private.

## Test the changed behavior once per relevant revision

| When | Run | Reuse rule |
| --- | --- | --- |
| During development | Fast affected tests and the nearest boundary failure case | Share expensive setup when each assertion gets isolated state. Do not repeat the whole suite for each agent. |
| Integrated candidate | Required local suites, security policy, recovery, realistic smoke test and documentation checks | Run each required job once. Running the same command directly and via a workflow wrapper is one check. GitHub Actions stays disabled. |
| After fixes | Reproduce the finding, run the regression test and all affected checks | Reuse an unaffected result only with matching input fingerprints and recorded provenance. Recheck the integrated path before sign-off. |
| Release | Package integrity, clean installation, upgrade, recovery, benchmark and offline checks as applicable | Reuse identical valid evidence. Identify missing platform or provider validation explicitly. |

Record the Git revision, worktree state, commands, inputs, tool and model versions, policy versions, fixture and dependency digests, outcomes and elapsed time. Invalidate dependent evidence when inputs, integration base or environment change. If the impact is unclear, run the broader suite. Keep fresh checks for authorization and external state. A skipped check never counts as a pass.

## Required code-review skill on every PR

1. Resolve the PR target to a fixed commit and record its merge base with the candidate. For the first branch the proposed target is `origin/main`. Verify a nonempty diff, list commits and include untracked source files. Confirm the spec from the linked GitHub issue or matching file under `docs/specs/`.
2. Run the owner's `code-review` skill using separate fresh reviewers in parallel. The **Standards** review checks the repository's documented conventions and the skill's code-smell baseline. The **Spec** review independently checks for missing, incorrect or unrequested behavior. The skill runs from the trusted review environment. It is not a runtime dependency.
3. Keep each report separate, with file references, counts and worst finding for that review. Fix confirmed defects on the same branch, add or update focused regression cases and verify the corrections. Repeat the review on the final candidate. New changes invalidate the previous review where applicable.
4. Tell the owner what failed, the consequence, what was fixed and how it was verified. For issues requiring a decision, give the options, trade-offs and recommendation. Preserve disputed findings with rationale. Never silently weaken a control or call an unresolved finding fixed.
5. Record the evidence for the tested revision. Verify that the reviewed source matches what is submitted. Human approval remains separate from the two technical reviews. Do not merge or publish a release without the owner's authorization.

## First PR authorship

A personal PR needs another eligible reviewer. The preferred alternative is a narrowly scoped GitHub App acting as the author with the owner reviewing. Confirm that the App can submit under the repository's collaborator restriction before relying on it. If unavailable, keep the reviewed local branch and use a trusted collaborator when available. Do not change protection or issue an invitation automatically. See [GitHub's required review rules](https://docs.github.com/en/pull-requests/how-tos/review-pull-requests/approving-a-pull-request-with-required-reviews).
