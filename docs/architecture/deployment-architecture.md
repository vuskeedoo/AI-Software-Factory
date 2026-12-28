# Deployment and recovery profiles

[Enterprise requirements](../specs/enterprise-requirements.md) · Proposed defaults

| Profile | Components | Boundary |
| --- | --- | --- |
| Lite | Python CLI, local API, Ollama and SQLite | Workstation only. Use synthetic inputs and simulations when execution isolation is absent. |
| Full | Disposable execution, PostgreSQL, local scans, policy and observability | Integration, load, recovery and private demo exercises |
| Enterprise | Helm on an existing cluster, approved providers and optional Terraform modules | Independent accounts, managed identity and distributed workers |

A trusted local controller can provide inference while an isolated worker tests a bounded change. On Windows, qualify Windows Sandbox before relying on it. Stage only a clean fixture and verified offline tools. Disable networking and clipboard sharing, exclude host credentials and the original checkout, bound execution and validate the returned evidence. See [Microsoft's configuration reference](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-configure-using-wsb-file). If isolation fails, report execution as blocked.

## Operator controls

Use the same validated configuration for the CLI and Grafana. Provide initialization, diagnostics, start and stop, status, configuration, demo and guest management, backup, restore and upgrade. Show pending changes before applying them. Keep credentials in a protected store outside configuration files.

Dev may use one API instance and fixed workers. Stage should exercise redundancy and promotion under a limited workload. Prod should support multi-zone redundancy and independent worker scaling. Configure availability, API replicas, worker floors and ceilings, GPU capacity, backpressure, scaling signals, backup cadence and retention separately per environment. Validate incompatible choices before deployment.

## Promotion and recovery

Promote the same tested artifact through dev, stage and prod. Bind each approval to its digest, target, configuration and operation. A changed artifact or destination requires a fresh decision. Dev automation stays within approved scope. Stage and prod require human approval.

1. Exercise worker loss, interrupted approvals and redelivery locally.
2. Restore synthetic SQLite and PostgreSQL state and reconcile access and receipts in isolation.
3. Use mocked Terraform provider tests and local policy checks for required recovery settings.
4. Verify actual cloud identity, database failover, restoration and zone recovery in an authorized environment.

Set recovery objectives per deployment. Record dataset size, hardware, scenarios and exclusions. Simulated infrastructure checks cannot establish production RTO or RPO. See [release evidence](../roadmap/release-milestones.md).
