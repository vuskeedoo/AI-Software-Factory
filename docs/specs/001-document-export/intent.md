# 001 · Export a document processing report

**Status** · Synthetic example for discussion

**Owner** · Sample service owner

## Request

I manage a tenant of the sample document service. I need a CSV of our completed document jobs so I can reconcile daily counts. I should be able to retry an interrupted download without creating extra exports. Other tenants' records and the documents themselves must stay private.

## What we already know

The demonstration runs locally using generated job records. It needs no access to a customer system. A release to a real environment is outside scope.

| Synthetic record | Tenant | Status |
| --- | --- | --- |
| A-001 | A | complete |
| A-002 | A | pending |
| B-001 | B | complete |

## Decisions for the sample owner

- Is a manual export enough for the first release?
- Should an expired export require a fresh request?
- Can we limit an export to 10,000 completed jobs and retain its output for 15 minutes?

The [draft specification](spec.md) uses proposed answers so reviewers can see their effect. Changing any answer requires reviewing the affected requirements.
