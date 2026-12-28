# Local operator guide

Follow [Quick start](../README.md) from a trusted checkout. Run the examples below from that directory with the virtual environment activated. Keep `FACTORY_HOME` on a private local volume outside Git. The default is `~/.ai-software-factory`. A single OS user owns the database and CLI. Use only synthetic requests.

## Try the workflow

1. Start the loopback console with `factory start` and issue `factory login` in a second terminal. The one-time code expires after 15 minutes. Sign out when finished. Stop the foreground server with Ctrl+C.
2. Choose **New request**. Use the default tenant export. Local Ollama must already serve `qwen3:4b` or `qwen3:8b`. Select **fixture** to use scripted agent responses, labeled separately. A model failure pauses the run.
3. Inspect the request, clarification and proposed defaults. Start a revised request if the defaults are wrong. Approve the exact spec to draft a plan. Inspect the plan. Its approval authorizes the isolated sample only. The software agent chooses a bounded filter expression. The platform and QA agents provide independent assessments. Mandatory tests live outside the editable workspace.
4. The local Git repo for the run starts with a seeded tenant error. The factory verifies that the protected guest test fails on the seed and passes on the new selector. Checkov examines the example Kubernetes manifest. Trivy examines the staged files for secrets and supported packages. OPA evaluates the local review decision. No deployment or real PR is created.
5. Select **Record approved rule** to promote the approved tenant rule. Submit a scheduled export request in the same project. Check the cited source. The second request requires fresh decisions and cannot implement scheduling. A different project receives no prior rule.

## CLI equivalent

```powershell
factory build --model qwen3:4b
factory status
factory status <run-id>
factory approve <run-id> <spec-revision>
factory work <run-id>
factory remember <run-id> <spec-revision>
factory approve <run-id> <plan-revision>
factory work <run-id>
factory memory --project documents
```

Use the revision printed at each decision. Each `work` resumes the next durable step. The process saves state between agent calls. After an abrupt stop, a lease may take ten minutes to expire. Resuming can rerun an interrupted check. No external deployment is supported. Review the generated work item and Git history in `$FACTORY_HOME/runs/<run-id>`. A CLI pause exits with code 2.

## Prepare the isolated build

Use a supported Windows host with Windows Sandbox enabled, `wsb.exe`, Git and a standard CPython 3.12 installation. The host stages a disposable standard library and the fixed service, selector and test files. Networking and clipboard are disabled. Input is mapped read-only. The only writable mapping is a temporary result directory. A failed probe blocks review.

Install trusted [Trivy](https://trivy.dev/), [OPA](https://www.openpolicyagent.org/) and [Checkov](https://www.checkov.io/) tools before disconnecting. The tested local setup uses Trivy 0.77.0 and OPA 1.23.3 in `.local/bin` and a separate Checkov environment. Verify downloads against publisher integrity metadata. In PowerShell, prepare the scanner cache while connected.

```powershell
python -m venv .local/iac
.\.local\iac\Scripts\python.exe -m pip install checkov==3.4.20
.\.local\bin\trivy.exe image --cache-dir .local/trivy-cache --download-db-only
factory doctor
```

`FACTORY_TOOLS` overrides the tools root. `FACTORY_TRIVY_CACHE` overrides the cache location. Trivy requires a database updated within 72 hours. Supply a verified offline transfer or repeat the explicit refresh when necessary. A missing tool, failed test, stale scan or missing decision blocks progression. Scanner scope is the synthetic candidate, not the whole host or installed enterprise inventory.

## Access, budgets and observability

`factory guest invite Alex --hours 2` creates one replay invitation. Use `factory guest list` and `factory guest revoke <id>`. Guests get the synthetic story only. Every API request checks the session. No email or invitation is sent automatically. See [security boundaries](../SECURITY.md).

Use `factory configure --set workers=1` to preview a change. Append `--apply <current-version>` to commit it. Use `--version <prior-version>` with the current apply version to restore an earlier profile. Project usage resets at midnight UTC. Reserve 4,096 tokens before each inference, reconcile the reported usage on success and retain the reservation on uncertain completion. A fixed single local inference slot limits GPU contention. External spending is disabled.

`factory grafana` exports three sanitized snapshots under `.local/grafana`. Configure a private Grafana instance's provisioning directory to use the generated `provisioning` folder on that same machine. It uses the bundled TestData CSV data source. Regenerate to capture new activity. Do not publish the dashboards. Interactive controls use the companion console. A native Grafana application and continuous telemetry remain future work.

## Evidence and limitations

Run `python -m pytest -q` and `ruff check src tests` in the prepared environment. Default tests substitute scanners, sandbox and models where indicated. Optional real qualification requires the tools above. [Repository settings checks](local-checks.md) are separate from live application readiness. The reference provides a local demonstration, not a general coding agent. Distributed workers, cloud failover, remote guest enrollment, production identity, managed plugins and automated release are outside this build.
