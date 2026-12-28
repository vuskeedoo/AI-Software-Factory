# Access control and evidence

[Master specification](../specs/spec.md) · Design draft

| Principal | Permitted by default | Requires additional authority |
| --- | --- | --- |
| Platform team | Operate the factory, manage configuration, review evidence and administer guest access | Time-limited elevation for privileged production tasks and an independent decision on protected changes |
| Developer | Submit and inspect assigned work, build and test in approved dev scope | Stage requests, wider data access and changes to protected controls |
| Invited guest | Replay approved synthetic examples during a time-limited visit | No live worker, real model, private data, deployment or administration permission |
| Agent | Use only the tools, workspace and evidence needed for an assigned task | No delegation can grant access beyond the caller, task and environment policy |
| Deployment worker | Verify a specific approved artifact and intended account | Promotion requires valid authorization for the exact target and operation |

Use roles plus project, environment, repository and operation attributes. Deny unassigned scope. Authenticate humans through the approved identity provider. For AWS workloads use [temporary role credentials](https://docs.aws.amazon.com/IAM/latest/UserGuide/best-practices.html). Only the trusted executor handles secrets.

## Private portfolio demonstration

Use [private onboarding](../specs/002-private-demo/spec.md) and keep the local listener on loopback by default. Remote viewing requires a private network path, HTTPS and an individual account. Use one-time enrollment codes, 15-minute redemption and a configurable viewing window of 24 hours by default. Revoke active sessions, streams and outstanding invitations together. Keep anonymous dashboards and public snapshots disabled. Enforce data isolation at the [Grafana data source](https://grafana.com/docs/grafana/latest/setup-grafana/configure-security/) and API.

## Independent review and audit

Keep merge approval separate from application authorization and AI review. Require explicit human approval for merging, stage and production promotion, paid provisioning, destructive changes, access expansion and permanent instruction changes.

Record the caller, agent, model version, assigned scope, tool, action, revision, decision references, policy version, authorization, evidence and outcome. Redact prompts, credentials and private data. Separate audit administration from worker access. Keep customer records out of public PR descriptions. See the [review process](../roadmap/implementation-roadmap.md).
