# Memory and recovery

[Master specification](../specs/spec.md) · Design draft

## What survives a run

| Record | Reuse rule | Commercial reference retention |
| --- | --- | --- |
| Working state | Resume the correct run after checking identity and revision | 24 hours after completion |
| Execution history | Keep redacted outcomes and evidence references | 90 days |
| Operational finding | Recheck source, time, version and scope before reuse | Revalidate within 30 days |
| Proposed lesson | Exclude from trusted rules until reviewed | Owner-managed review queue |
| Approved lesson | Cite the approved source and version | Review annually |
| Architecture decision | Resolve supersession and preserve history | Until superseded |
| Audit evidence | Independent storage with restricted administration | Organization policy |

A deployment may choose stricter policies. Use scoped relational records initially. Optional vector search must preserve the same access and revocation rules.

## Read and write rules

Derive organization, team, project, repository, agent, user and session boundaries from authenticated context. Constrain queries before returning snippets or embeddings. Do not make one account's operational history visible to another. Share approved standards through reviewed releases.

Treat source files, messages, logs and model output as evidence with provenance. They cannot change system policy. Only verified results become observations automatically. A curator may propose a change. Record the accountable person's decision before an item becomes a standing instruction. Keep the independent reviewer blind to prior conclusions until it has examined the current evidence.

On disagreement, inspect current evidence, quarantine unreliable observations and refer policy conflicts to the owner. Remove retired content from active retrieval and invalidate caches and derived indexes. Track deletion across backups under the applicable retention policy. After restoration, reapply revocations and deletions before granting access.

## Recovery exercise

Restore a backup taken before a completed action and a permission revocation. Compare the restored state with an independent receipt ledger, deny stale access and reconcile the completed operation before enabling writes. Prove that duplicate delivery yields one published result. Measure outage to safe service restoration separately from the age of the newest continuously recovered data. Keep local and cloud measurements separate.
