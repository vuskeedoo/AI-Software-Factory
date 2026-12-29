# 001 · Illustrative implementation plan

**Discussion only** · This example shows what would follow acceptance of the [specification](spec.md). No code, test run, approval or deployment is represented here.

| Order | Owner | Work and exit condition |
| --- | --- | --- |
| 1 | Orchestrator | Confirm the owner, scope, target revision and open decisions in [intent.md](intent.md). Stop if the specification or plan lacks the required approval for the next step. |
| 2 | Architect and planner | Inspect the target application. Identify the existing identity checks, queue, storage and rollback mechanism. Replace these proposed work areas with verified file paths before implementation. |
| 3 | QA | Prepare independent fixture, access, restart, expiry and volume tests for AC-01 through AC-06. Preserve the approved expected results. |
| 4 | Software engineer | Implement request, status and download handling, tenant checks, export generation and retry reconciliation in an isolated workspace. |
| 4 | Platform engineer | In parallel, prepare disposable local storage, resource limits, cleanup and a worker interruption test. Coordinate shared-file changes with the software engineer. |
| 5 | Independent reviewer | Compare the combined change against every acceptance criterion. Review local test output, Checkov and Trivy results where applicable, and the OPA decision. Flag missing evidence or inapplicable checks explicitly. |
| 6 | Orchestrator | Present a single review package containing the tested revision, requirements, results, unresolved risks and rollback instructions. Stop before external publication, merge or promotion without the corresponding authority. |

## Demonstrating lasting memory

After the first feature is approved, start a new session and request scheduled delivery. A successful recall should cite the approved tenant boundary, identify newly introduced data flows and ask who may receive reports. The test fails if the factory assumes the original approval permits sending a report.
