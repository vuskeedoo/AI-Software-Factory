# Enterprise requirements

[Master specification](spec.md) · Design draft

## Portability

Keep the public monorepo independent of any customer. Keep production configuration, hostnames, accounts, user lists, private connectors and run history with the customer. A private deployment can bring its own infrastructure. A public build must run without customer access.

| Boundary | Reference implementation | Replacement requirement |
| --- | --- | --- |
| Workforce and application sign-in | IAM Identity Center for AWS access, OIDC for application sign-in, Microsoft Entra ID support | Preserve named identities, group changes, MFA policy and revocation. Workers use task-scoped temporary roles. |
| Inference | Ollama with local Qwen3 baselines | Allow a private endpoint such as vLLM or an approved managed service. Test model capability, region, context, cost and data policy before routing. |
| Persistence | SQLite in Lite, PostgreSQL in Full, compatible Aurora PostgreSQL in enterprise | Validate driver, migration, extension and recovery behavior. Aurora MySQL requires a separate compatibility path. |
| Job delivery | Database queue with a common worker contract | An existing broker must pass lease, retry, duplicate delivery, cancellation and recovery tests. |
| Security checks | Checkov for infrastructure, Trivy for packages, images, secrets and inventory, OPA for policy | Normalize inputs and preserve the applicable evidence for each required control. Missing capabilities block that operation. |
| Findings and dependencies | DefectDojo accepts scanner reports. Dependency-Track accepts CycloneDX inventories. | Keep the vulnerability report separate from the inventory. Retry reporting outages unless the policy requires a receipt before proceeding. |
| Operations | OpenTelemetry and Grafana | Use existing observability infrastructure. Restrict data at the source. Keep CLI and API usable during dashboard outages. |
| Events | Local notifications and a generic webhook | Teams, Slack, email, GitHub and Jira adapters require approved recipients and redaction. Keep outbound delivery disabled by default. |

## Independent environments

Use one commercial orchestration service with independent workers in separate dev, stage and prod accounts. Cross-account messages carry a scoped work reference and a bounded result. Each worker validates its account, project, intended action, artifact and approval before acting. Keep the credential provider, secrets, operational memory and privileged execution in the destination environment.

Provisioning remains optional. An installation using an existing cluster, database and identity provider must not have to own them. Record effective versions, unsupported features and connectivity requirements in a preflight report. See [deployment profiles](../architecture/deployment-architecture.md).

## Operator experience

The first Grafana views cover factory operations, workflow inspection and agent performance. Follow with security, knowledge, infrastructure, inference, cost, recovery and executive summaries. A Grafana application can provide interviews, approvals and settings through the authenticated API. Expose task ownership, blocked reasons, delays, budgets and evidence. Never expose raw credentials, private prompts or internal model reasoning.

The [private demonstration](002-private-demo/spec.md) uses individually revocable access. The portfolio example can show generated organizations, developers, task histories, findings, failures and recovery exercises. Keep the curated guest dataset and all guest identities outside the public distribution.

## Evaluation boundary

A successful local rehearsal supports claims about that workload only. Document differences between synthetic results and the target environment. Run real enterprise and cloud checks solely in an authorized installation. Keep [government cloud readiness](../security/government-cloud-readiness.md) as its own assessment.
