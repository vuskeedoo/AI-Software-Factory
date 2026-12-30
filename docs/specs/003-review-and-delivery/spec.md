# 003 · Review and delivery

An operator wants to take a verified change through a human decision, a protected pull request and a sequence of health-checked promotions. Use synthetic data and perform the full rehearsal locally. Keep the reference application bounded to the document selector. Approval of this feature authorizes implementation and a single PR for review. It grants no release authority.

| ID | Acceptance criterion |
| --- | --- |
| D1 | Provide Approve, Request changes and Reject in the operator dashboard, CLI and authenticated API. Show the actual diff, evidence, destination, status, decision history and next action. Guests have no delivery access. Rejection ends the run and retains evidence. |
| D2 | Bind each decision to the work item, verified commit and content, tests, source revision, operation, destination and settings. Revalidate the workspace, active memory and evidence before advancement. Record the actor and time. Refuse stale decisions, races, replays and out-of-order operations. |
| D3 | Pass human feedback to the engineer. For this sample the reviewer can request which predicate to evaluate first. Keep both filters, enforce the repair budget, run fresh checks and require another decision on a different commit. Other changes require a revised specification. |
| D4 | Support the built-in repository and an operator-mapped existing Git application with a compatible selector. Pin main, preserve unrelated files and never modify the source checkout. Only the selector enters the staged application branch. |
| D5 | Approval prepares a local PR by default. Exercise a separate human merge decision in the local mirror. Offer opt-in GitHub App PR creation for an explicitly authorized target with a separate branch publisher. Check protection and exact refs. Never bypass protection, approve or merge on GitHub. Verify an external merge before promotion. |
| D6 | Promote one immutable artifact through distinct dev, stage and prod destinations in order with explicit human decisions. Provide replaceable local, Kubernetes and enterprise adapters. Default to local simulation, keep fixtures local and use synthetic transports for integration tests. |
| D7 | Verify each installation and prior environment before promotion. Restore and verify the prior state on failed health. Persist receipts, reconcile interruptions and stop on uncertainty. Offer a scoped lesson only after explicit approval. Support later recall, expiry and retirement. |

Use the existing [project specification](../spec.md), [access rules](../../security/access-control.md) and [deployment profiles](../../architecture/deployment-architecture.md). Live cloud operations and a real application deployment are outside the rehearsal. The test of the GitHub adapter uses a synthetic repository and HTTP responses. The repository PR delivering this change is separate.
