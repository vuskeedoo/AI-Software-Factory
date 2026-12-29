# 002 · Private demo access and budget controls

**Agreed design** · [Request](intent.md) · [Local implementation and limits](../../local-factory.md)

The time limits below are configurable defaults. This document contains no working credentials.

## Show someone the demo

1. Start the demo on the operator's computer. By default, the browser and API listen only on loopback. Keep backend ports private.
2. For a remote visit, allow access through an approved private network and authenticated HTTPS gateway. Leave public ingress, anonymous sign-in, self-registration, external dashboards and public snapshots disabled.
3. Select **Guests → Invite**, identify one visitor and choose an end time. Default to a 24-hour viewing window starting at issuance. Show the exact expiry before confirmation.
4. Give that visitor a one-time enrollment code privately. The proposed code expires in 15 minutes or when redeemed. Validate the invited identity, rate-limit attempts and consume the code atomically. Keep credentials out of Git, URLs, command history, telemetry and screenshots. The visitor signs in with their own account.
5. Select **Revoke** to close active sessions and live streams, deny subsequent requests and cancel outstanding codes. Renew access with a new invitation.

## Boundaries

- Guests may view and replay recorded synthetic runs, including a [document export](../001-document-export/spec.md). A replay uses stored events and consumes no model or cloud budget. Label replays clearly.
- A later interactive exercise can present choices in an isolated, predefined scenario. Keep synthetic identities, events and results separate from live inference, integrations, accounts and repositories.
- Use a separate Grafana instance or organization restricted to the synthetic data source. Enforce authorization on every API and data request, including direct requests outside the UI. A guest cannot use the CLI to bypass these limits.
- Guests cannot modify settings, submit prompts to a live model, read private memory, approve work, send notifications, change code or deploy. An enterprise deployment starts with guest access disabled.
- Keep only the guest identifier, issuer, access scope, issue and expiry times, redemption and revocation events in the access audit. Never log the invitation code.

## Manage limits

Provide **Settings → Budgets** and an equivalent CLI using the same policy service. Select an environment and a profile, edit the desired limits, preview the effective values and affected runs, then apply or revert a version. Record the actor, reason and changed values.

| Setting | Enforcement |
| --- | --- |
| Paid inference and cloud spending | Local demo ceiling of $0. Refuse paid fallback and unknown-priced external calls. |
| Tokens, wall time and retries | Show per-run usage and remaining allowance. Pause work at the hard limit. |
| Parallel jobs and inference requests | Queue excess work. Reserve capacity before starting each worker. |
| Organization, project, workflow and agent limits | Enforce all applicable ceilings. A narrower scope can reduce access but cannot raise an inherited ceiling. |

Use a shared reservation ledger for concurrent workers. On restart, reconcile unfinished requests before returning budget. Lowering a ceiling below current use blocks new work and pauses active work at a safe checkpoint. A guest cannot change any limit.

## Acceptance tests

| ID | Scenario | Expected outcome |
| --- | --- | --- |
| AC-01 | Open a fresh installation from another machine or access a backend directly. | No public or direct backend access. Local access requires authentication. |
| AC-02 | Redeem the same code concurrently, use an expired code or use the wrong identity. | Only one valid redemption succeeds. Other attempts receive no session. |
| AC-03 | Revoke one of two visitors while both are watching. | That visitor loses access, including live streams. The other remains authorized. |
| AC-04 | Request an unrelated data source, a real deployment or an approval as a guest. | The service denies the request and records the denial without leaking data. |
| AC-05 | Two workers request the final available allowance at the same time. | Only work covered by the remaining budget starts. Restarting does not reset the allowance. |
| AC-06 | Try to exceed an inherited ceiling, then apply and revert a smaller limit. | UI and CLI show the same ceiling, refuse the increase and record both valid changes. |
| AC-07 | Inspect a public build, logs and exported dashboard definitions. | No visitor records, credentials, private endpoints or curated demo data are present. |

## Review references

[Grafana security guidance](https://grafana.com/docs/grafana/latest/setup-grafana/configure-security/) explains why the data source must restrict queries. [OWASP session management](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) describes server-side expiry and invalidation.
