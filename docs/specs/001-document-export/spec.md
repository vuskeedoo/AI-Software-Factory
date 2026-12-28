# 001 · Tenant-scoped CSV export

**Draft for review** · [Original request](intent.md) · [Illustrative plan](plan.md)

**Scope** · Local demonstration with synthetic records only

**Approval** · Pending. The proposed limits below are examples.

## Outcome

An authorized user can request a report of completed jobs for their tenant, check its progress and retrieve the CSV while access remains valid. The report includes only the job ID and status. A retry must not create a second visible result.

## Proposed behavior

The service derives tenant membership from the authenticated session. It checks current permissions on request, status and download. A worker produces a report in a private, tenant-scoped location. Each request has a key scoped to the tenant and requester. Repeated submissions with the same key and parameters return the same job. Conflicting parameters are rejected.

The first version offers manual exports only. Scheduled delivery, real customer records, document bodies, email and external storage are outside scope. The sample limits are 10,000 rows per export and a 15-minute lifetime after completion.

## Acceptance criteria

| ID | Test | Required result |
| --- | --- | --- |
| AC-01 | Request an export as tenant A using the three [fixture records](intent.md). | The CSV contains the header and exactly one row, `A-001,complete`. |
| AC-02 | Request the status or download of tenant A's job as tenant B. | The response matches an unknown job. It reveals no job details, filenames or rows. |
| AC-03 | Revoke the requester's access after the file is ready. | The next download is denied even if the requester has the old link. |
| AC-04 | Stop the worker after saving its output but before acknowledging the task. Resume and deliver the same task twice. | One job and one published result remain. The audit record identifies the retry. |
| AC-05 | Advance a test clock to the expiry time. | Download is denied at expiry. A cleanup pass removes the file. A fresh request is required. |
| AC-06 | Request 10,000 completed rows, then 10,001. | The first report contains exactly 10,000 data rows. The second returns a documented limit error without publishing a partial file. Record duration and peak memory. |

## Release and recovery

Any cross-tenant disclosure, stale authorization or duplicate publication blocks release. Disable new requests and downloads on failure, stop affected workers, quarantine outputs and restore the previous service revision. Recheck access and outstanding jobs before resuming.

## What a future run may reuse

Once approved, the tenant boundary is a reusable project decision with this file revision as its source. A later request for scheduled delivery must establish the destination, access rules and retention period before expanding scope. The original approval cannot authorize the later change.
