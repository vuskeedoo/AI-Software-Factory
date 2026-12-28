# Threat model

[Access control](access-control.md) · Design draft

The highest-impact boundaries are between an untrusted request and trusted policy, generated code and the workstation, a work item and another project's memory, a signed artifact and its release target, and a visitor and the operator's environment.

| Failure scenario | Preventive control | Negative test |
| --- | --- | --- |
| A repository instruction asks an agent to expand its access | Derive permissions outside model context. Deny tools that would exceed scope. | A synthetic instruction cannot grant a new tool or write a standing rule. |
| Generated code reads the operator's files | Use isolated execution with minimal inputs, restricted egress and bounded resources. | A benign probe cannot see a host-only marker. An unavailable sandbox blocks execution. |
| A builder silences a failure | Keep mandatory tests, policy and release logic outside the builder's control. | A removed check, empty report or malformed result cannot satisfy the gate. |
| A stale approval releases a different change | Verify actor, artifact, operation, account, expiration and single use at execution. | Alter the revision or target after approval. Execution stops. |
| A retry duplicates a deployment | Record operation IDs, query destination receipts and reconcile uncertain outcomes. | Stop the worker just before acknowledgement and redeliver twice. |
| One visitor retrieves operator data | Restrict the synthetic source and underlying API independently of dashboard filters. | Direct access outside the guest scope is denied before and after revocation. |
| A dependency, tool or model changes unexpectedly | Pin evaluated versions, verify provenance and integrity, run regression tests and quarantine suspect components. | An unknown artifact or stale required scan blocks release. |
| Concurrent requests exceed a limit | Reserve capacity centrally and reconcile abandoned work. | Two workers cannot both spend the final unit of allowance. |

## Operational response

The platform team can suspend a run, agent, environment or the entire factory. Independently revoke credentials, freeze deployment and quarantine unsafe models or memories. Preserve redacted evidence and reconcile pending operations before authorized recovery.

Required checks fail closed. Optional reporting integrations queue redacted receipts for retry. If a service is mandatory for the requested operation, hold the operation until its evidence is available. Treat an unavailable model, missing inference budget or missing required memory as a visible blocked state.

Use the [OWASP AI Agent Security guidance](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html) to review changes to trust boundaries.
