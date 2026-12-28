# Design goals

These are acceptance goals for the planned platform. The current checks cover repository settings.

## Boundaries that should survive a technology change

| Boundary | What an implementation must demonstrate |
| --- | --- |
| Model inference | Complete a run with a local model. Replacing the provider must preserve tool permissions and avoid an implicit fallback to a paid service. |
| Orchestration | Resume an interrupted run from a verified checkpoint without repeating a completed external action. Record which agent owns the next step. |
| Execution | Constrain each worker to its task, workspace, time budget and allowed tools. A builder cannot approve its own release. |
| Durable memory | Keep verified observations separate from proposed lessons and approved decisions. Record the project, source, time, version and expiration. Support inspection, correction and removal. |
| Delivery | Require human authorization for merges, production changes, provisioning paid resources, destructive actions and expanded privileges. Bind it to the revision, target and requested operation. |
| Operations | Expose run status, agent handoffs, queue depth, timings and failures without exposing prompts or customer data. A dashboard and CLI should use the same permission model. |

## Evidence for an enterprise evaluation

- **Isolation** — Run two projects with similar names. Verify that neither can retrieve the other's code, memories or approvals. Record denied access.
- **Recovery** — Stop a worker after a completed operation and resume the job. Confirm that the original result is reused and the operation occurs once.
- **Scale** — Increase the number of requests and workers separately. Publish hardware, model, workload, queue wait, throughput, p95 latency, failure rate and peak memory. Identify when the system starts refusing extra work.
- **Security** — Attempt to bypass a failed check or reuse an approval for a changed revision. Verify that enforcement happens outside the language model.
- **Portability** — Replace a provider in a controlled test and run the same acceptance cases. Keep organization-specific code and configuration in a separate private environment.

Each claimed capability should link to a reproducible test and its limitations. Synthetic measurements describe the tested workload only.
