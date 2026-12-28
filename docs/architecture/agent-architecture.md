# Agent responsibilities and evaluations

[System design](system-design.md) · Design draft

## First six roles

| Role | Owns | Cannot authorize |
| --- | --- | --- |
| Orchestrator | Intake, clarification, assignments, decision history and escalation | Its own authority or a protected action |
| Architect and planner | Design options, impact analysis and ordered tasks | A change to approved scope |
| Software engineer | Application changes and repairs in an assigned workspace | Changing mandatory acceptance criteria |
| Platform engineer | Runtime configuration, infrastructure proposals and recovery | Live promotion or new spending |
| QA engineer | Independent tests from approved requirements and negative cases | Suppressing a failed required check |
| Independent reviewer | Combined change, fresh evidence and unresolved risk | Human approval or self-approval |

Split out requirements, architecture, planning, security, performance, cost, release, SRE, documentation and knowledge curation as the workload warrants. A specialized agent is optional. Required security controls always run. Record which logical role, model, tools and scope were used. A role may share a model while retaining a separate context and permissions.

## Conflicts and retries

When specialists disagree, compare the alternatives against the same requirements. Cite evidence, record trade-offs and escalate unresolved risk. Route failed checks back to the responsible role. Stop after three remediation attempts by default, on repeated identical failures, or at the configured budget. A correction must pass an independent retest.

## Model gateway

Profiles request capabilities, context and data handling. Start with one concurrent local inference and the installed Qwen3 4B and 8B baselines. Evaluate Ministral, Granite and a coding model before replacing any baseline. External models require explicit approval, a compatible data boundary and a nonzero budget when billable. A simulation or replay is labeled as such.

## Benchmark design

Run the same synthetic tasks against a single agent, a team, a team with approved memory, and a team with historical lessons. Freeze the fixtures, independent checks, models, tools and total budgets. Label cold and warm starts, use repeated trials for model comparisons, and keep held-out cases out of retrieved history.

Report acceptance rate, first-pass correctness, escaped defects, regressions, policy violations, retrieval accuracy, human intervention, repair attempts, elapsed time, tokens, cost and peak memory. Show when a single agent performs better. A fast policy violation still fails.
