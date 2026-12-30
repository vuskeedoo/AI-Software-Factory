# AI Software Factory

**Master specification · Local implementation**
This specification describes target capabilities. See the [local operator guide](../local-factory.md) for working features and limitations. Milestones describe acceptance criteria.

## What a successful run looks like

An engineer asks for a report of completed document jobs. The orchestrator reads the sample service, identifies the existing tenant boundary and asks which fields, volume and retention period are acceptable. It saves the decisions in version control. Independent agents build and verify a change in isolation. An operator can interrupt the run, resume it and inspect the evidence for the exact revision under review.

The following day, a new session asks for scheduled exports. The factory cites the approved tenant rule, asks about recipients and retention, and refuses to reuse yesterday's authority to deliver a file. Use [the synthetic document service](001-document-export/spec.md) for this demonstration. Its thresholds are sample inputs.

## What a user can request

| Outcome | Where the run stops |
| --- | --- |
| Investigate | Evidence and outstanding questions, with no source modification |
| Specify | Reviewed intent and a draft specification |
| Plan | Ordered implementation tasks, dependencies, proof and recovery steps |
| Build | Isolated feature change and local verification evidence |
| Review | Independent findings against the requested change |
| Release | Authorized promotion of a verified artifact to a named environment and health checks |
| Maintain | Diagnosis, a follow-up request or an approved recovery action |
| End to end | Chain the authorized stages and pause at every required decision |

## Engineering contract

| ID | Requirement | Proof |
| --- | --- | --- |
| F01 | Keep the request, design and implementation plan under `docs/specs/<work-id>/` as `intent.md`, `spec.md` and `plan.md`. Include acceptance criteria, data flows, scale, risks and recovery. | A new session reconstructs the next permitted action from approved revisions. An altered requirement forces review of affected decisions. |
| F02 | The runtime enforces workflow order. Agents can propose work within the user's scope. Substantial changes require an accepted spec and plan before editing code. | A rejected or outdated plan cannot authorize a build. Routine maintenance stays inside its explicit prior authorization. |
| F03 | Six initial agent roles use independent context and allowed tools. Schedule only work needed for the request. | Independent tests detect a seeded tenant error. The builder cannot change the required acceptance check or its verdict. |
| F04 | Persist progress and approved knowledge separately. Recheck authority on resume. | A worker stops after publishing a synthetic result. After restart, duplicate delivery creates no additional published result. |
| F05 | Gate release on required tests, scans, approvals and the artifact identity. | A missing mandatory check, mismatched artifact, wrong account or spent authorization blocks promotion. |
| F06 | Provide equivalent CLI and API authorization, operator views in Grafana and a private synthetic demo. | A revoked visitor loses all direct and live access. Guest playback uses no model, cloud account or customer data. |
| F07 | Work offline after preparation, respect budgets and preserve model and provider choice. | Disable network access and prove one real local model call. Report a blocked provider explicitly. No paid fallback. |
| F08 | Make quality measurable against a single-agent baseline. | Compare equivalent workloads and publish failures, human interventions, time and token usage alongside successes. |

## Read next

- [Review and delivery requirements](003-review-and-delivery/spec.md) and [operator workflow](../delivery.md)
- [Enterprise requirements](enterprise-requirements.md) and [deployment profiles](../architecture/deployment-architecture.md)
- [System design](../architecture/system-design.md), [agents](../architecture/agent-architecture.md) and [memory](../architecture/memory-architecture.md)
- [Threat model](../security/threat-model.md), [access controls](../security/access-control.md) and [government cloud readiness](../security/government-cloud-readiness.md)
- [First combined PR and review process](../roadmap/implementation-roadmap.md) and [milestone evidence](../roadmap/release-milestones.md)

## Reference

The factory separates clarification, implementation and independent evaluation using [Feature Dev](https://github.com/anthropics/claude-plugins-official/blob/main/plugins/feature-dev/README.md) and [Building effective agents](https://www.anthropic.com/research/building-effective-agents) as references. The workflow adapts [Anthropic's AI-native SDLC playbook](https://claude.com/resources/articles/the-ai-native-sdlc-playbook). The factory owns its protocols, permission checks and audit record. The reference project has selected [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) for the first implementation package. Include the license at the repository root and review third-party terms separately.
