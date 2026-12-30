# Local operator guide

Follow [Quick start](../README.md) from a trusted checkout. Run the examples below from that directory with the virtual environment activated. Keep `FACTORY_HOME` on a private local volume outside Git. The default is `~/.ai-software-factory`. A single OS user owns the database and CLI. Use only synthetic requests.

## Try the workflow

1. Start the loopback console with `factory start` and issue `factory login` in a second terminal. The one-time code expires after 15 minutes. Sign out when finished. Stop the foreground server with Ctrl+C.
2. Choose **New request**. Use the default tenant export. The console, CLI and API default to `qwen3:8b`. Select `qwen3:4b` for a smaller model or **fixture** for scripted responses. Run `factory doctor` to see which models Ollama can serve locally. If the selected model is unavailable, the run pauses without switching models.
3. Inspect the request, clarification and proposed defaults. Select **Answer a question or revise scope** to record a clarification. This supersedes the draft, retires its promoted decision and requires fresh approvals. The CLI equivalent is `factory revise <run-id> <revision> "Only manual downloads for the requester"`. Approve the exact spec to draft a plan. Inspect the plan. Its approval authorizes the isolated sample only. The software agent chooses a bounded filter expression. The platform and QA agents provide independent assessments. Mandatory tests live outside the editable workspace.
4. The local Git repo for the run starts with a seeded tenant error. The factory verifies that the protected guest test fails on the seed and passes on the new selector. Checkov examines the example Kubernetes manifest. Trivy examines the staged service, selector and manifest for secrets and inventories the factory dependency lock. A missing package invalidates its report. OPA evaluates the local review decision. The agent workflow stops at review. Open **Reviews** to [review, repair or deliver the change](delivery.md). Each later action needs a separate decision.
5. Select **Record approved rule** to promote the approved tenant rule. Submit a scheduled export request in the same project. Check the cited source. The second request requires fresh decisions and cannot implement scheduling. A different project receives no prior rule.

## CLI equivalent

Run `factory build` for Qwen3 8B or use `factory build --model qwen3:4b` for Qwen3 4B. Resuming or revising an existing run keeps its original model.

```powershell
factory build
factory status
factory status <run-id>
factory approve <run-id> <spec-revision>
factory work <run-id>
factory remember <run-id> <spec-revision>
factory approve <run-id> <plan-revision>
factory work <run-id>
factory memory --project documents
```

Use the revision printed at each decision. Each `work` resumes the next durable step. The process saves state between agent calls. Excess work enters a durable waiting state. The console polls for capacity every two seconds. With only the CLI open, resume the waiting ID with `factory work <run-id>`. After an abrupt stop, a lease may take ten minutes to expire. Recovery charges the uncertain interval since the last checkpoint, capped at the lease duration. Check the remaining allowance before resuming. Resuming can rerun an interrupted check. Use `factory delivery <run-id>` to see current decision options. Review the generated work item and Git history in `$FACTORY_HOME/runs/<run-id>`. A CLI pause exits with code 2.

## Dates and logs

The factory displays local dates with seconds, a zone label and a UTC offset, for example `2026-12-28 21:01:22 PST (UTC-08:00)`. The default is `America/Los_Angeles`. It switches between PST in winter and PDT in summer. During the fall clock change, the UTC offset distinguishes the two occurrences of the same local time.

Select **Time zone** in the operator console, preview a zone and select **Save time zone**. The CLI uses the same preference, stored in the private factory database. It applies to all projects under that factory home and survives restarts. After a CLI change, refresh open browser tabs. Regenerate Grafana snapshots to pick up changes. A console running the previous version needs a restart after installing the updated dependency lock.

```powershell
factory timezone
factory timezone America/New_York
factory timezone America/Los_Angeles
factory logs
factory logs <run-id>
factory --raw-timestamps status <run-id>
```

Use an IANA time zone name or UTC. The shortcuts PT, PST and PDT all select Pacific Time with daylight saving. The CLI formats invitation redemption and expiry, run updates, event history, memory expiry and scanner database dates. **Run history** in the console shows timestamped steps. `factory logs` shows operator events including invitation deadlines when recorded. Keep audit output private.

The preference only changes how times appear. Stored audit records, API timestamps, access checks, lease durations and midnight UTC budget resets retain their original meaning. API responses keep timestamp values and supply formatted labels such as `expires_display` alongside them. For scripts, place `--raw-timestamps` before the CLI command to preserve the previous timestamp and event detail formats.

## Prepare the isolated build

Use a supported Windows host with Windows Sandbox enabled, `wsb.exe`, Git and a standard CPython 3.12 installation. The host stages a disposable standard library and the fixed service, selector and test files. Networking and clipboard are disabled. Input is mapped read-only. The only writable mapping is a temporary result directory. A failed probe blocks review.

Install trusted [Trivy](https://trivy.dev/), [OPA](https://www.openpolicyagent.org/) and [Checkov](https://www.checkov.io/) tools before disconnecting. The Windows profile verifies package metadata from the dedicated Checkov environment below. The tested local setup uses Trivy 0.77.0 and OPA 1.23.3 in `.local/bin` and a separate Checkov environment. Verify downloads against publisher integrity metadata. In PowerShell, prepare the scanner cache while connected.

```powershell
python -m venv .local/iac
.\.local\iac\Scripts\python.exe -m pip install checkov==3.4.20
.\.local\bin\trivy.exe image --cache-dir .local/trivy-cache --download-db-only
factory doctor
```

`FACTORY_TOOLS` overrides the tools root. `FACTORY_TRIVY_CACHE` overrides the cache location. Trivy requires a database updated within 72 hours. Supply a verified offline transfer or repeat the explicit refresh when necessary. A missing tool, failed test, stale scan or missing decision blocks progression. Scanner scope is the synthetic candidate, not the whole host or installed enterprise inventory.

## Access, budgets and observability

`factory guest invite Alex --hours 2` creates one replay invitation. Use `factory guest list` and `factory guest revoke <id>`. Guests get the synthetic story only. Every API request checks the session. No email or invitation is sent automatically. See [security boundaries](../SECURITY.md).

Use `factory configure --set workers=1` to preview a change. The default scope covers all local projects. Narrow it with `--scope documents`, `--scope documents/build` or `--scope documents/build/qa`. Child profiles inherit the stricter ceilings. These limits apply to cumulative run or project usage at the named step. Use `--reason "Reduce workstation load"` to record the change. Append `--apply <current-version>` to commit it. Use `--version <prior-version>` with the current apply version to restore an earlier profile. Project usage resets at midnight UTC. Reserve 4,096 tokens before each inference, reconcile the reported usage on success and retain the reservation on uncertain completion. A single local inference slot limits GPU contention. An uncertain timeout retains the slot until the four-minute lease expires. External spending is disabled.

`factory grafana` exports three sanitized snapshots under `.local/grafana`. Configure a private Grafana instance's provisioning directory to use the generated `provisioning` folder on that same machine. It uses the bundled TestData CSV data source. Regenerate to capture new activity. Do not publish the dashboards. Interactive controls use the companion console. A native Grafana application and continuous telemetry remain future work.

## Restore drill

After tool preparation, run `python -I -B scripts/qualify_local.py` from the project root in the activated environment. The script approves **only its own disposable synthetic example**, uses live local inference and the isolated checks, and restores a quiescent SQLite backup and Git directory to a fresh location. The guest worker exits after saving its result, before acknowledging the job. Two redeliveries must leave exactly one result. The restored factory verifies its Git revision, usage, history and scoped memory, then requests scheduling without inheriting approval. The drill also requests a repair, repeats the checks, merges the local PR and promotes the same artifact through three local targets. It tests the installed dev selector in isolation and verifies lesson recall after reopening the store. The temporary store is removed when the drill exits. This exercise needs no AWS credentials and does not measure cloud recovery time.

## Evidence and limitations

Run `python -m pytest -q` and `ruff check src tests` in the prepared environment. Default tests substitute scanners, sandbox and models where indicated. Optional real qualification requires the tools above. [Repository settings checks](local-checks.md) are separate from live application readiness. The reference provides a local demonstration, not a general coding agent. Distributed workers, cloud failover, remote guest enrollment, production identity, managed plugins and automated release are outside this build.
