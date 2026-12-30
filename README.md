# AI Software Factory

A local-first engineering platform for taking a feature request from design review to a tested, reviewable change. The goal is to let teams use their own models, infrastructure and deployment tools while keeping control of permissions and releases.

**Local developer preview** · Six roles use LangGraph, Ollama and SQLite to change a synthetic document selector. The private console supports review, repair, a local Git merge and health-checked promotions through simulated environments. Three Grafana snapshots show activity. The [delivery guide](docs/delivery.md) explains optional repository, GitHub App, Kubernetes and enterprise adapters. The default installation has no external delivery credentials or targets.

[Run locally](docs/local-factory.md) · [Master specification](docs/specs/spec.md) · [Architecture](docs/architecture/system-design.md) · [Roadmap](docs/roadmap/implementation-roadmap.md) · [Security](SECURITY.md) · [Apache 2.0](LICENSE)

## Quick start on Windows

Use Python 3.12 and a trusted checkout. After dependency preparation, the scripted fixture can reach both decision points without a model or cloud connection.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe -m pip install --no-deps --no-build-isolation -e .
.\.venv\Scripts\factory.exe doctor
.\.venv\Scripts\factory.exe start
```

For subsequent sessions, `./Start-Factory.ps1` starts the console and prints one private sign-in code in your terminal. Keep that terminal out of recordings and screen shares.

Open [the local console](http://127.0.0.1:8765). In a second terminal in this directory run `.\.venv\Scripts\factory.exe login`. Use the one-time code with the name `operator`. Choose **New request** and the default export. New requests use **Qwen3 8B** by default. Select **qwen3:4b** to use less memory or **fixture** for scripted responses. Live inference requires the selected model in local Ollama. See [the build prerequisites](docs/local-factory.md) before approving implementation.

Times default to Pacific Time (`America/Los_Angeles`, PST or PDT). Use **Time zone** in the operator console or run `.\.venv\Scripts\factory.exe timezone` to check the saved preference. See [dates and logs](docs/local-factory.md#dates-and-logs) for other zones and machine-readable output.

## The demonstration

Ask the factory to add a data export to a sample service. It should establish who may export data, agree on a capacity target and define a rollback condition before it writes code.

1. The orchestrator records the acceptance criteria and the decisions behind them.
2. A builder changes the service in an isolated workspace. A separate reviewer and test author check the result, including an attempt to read another tenant's data.
3. A failed check sends the change back for repair. A passing change produces a local report with the exact revision, test output and recovery steps.
4. Open **Reviews**. Approve, request a repair or reject the revision. The local merge and each promotion require separate decisions. A changed revision needs fresh verification and approval. After delivery or a verified rollback, you can save a project lesson.
5. In a new session, ask for scheduled exports. The factory should recall the approved tenant boundary, show its source and ask about the new retention requirements.

The [design goals](docs/design-goals.md) describe how to test memory, isolation and scale.

## Run the checks

Use Python 3.12 in the prepared environment. The offline tests use synthetic settings and need no credentials, model server, containers or network connection.

```sh
python -m pytest -q
python -m ruff check src tests scripts
```

To audit the live repository, a maintainer with GitHub administration read access can use an authenticated [GitHub CLI](https://cli.github.com/) session.

```sh
python -I -B checks/repository.py
```

The audit makes three read-only requests to GitHub for this repository, its Actions permissions and protection on `main`. Exit codes are 0 for a match, 1 for a policy violation and 2 for incomplete access or request failure. It does not update settings or start workflows.

## Contributing

This repository is public for inspection. Only the owner and invited collaborators can submit and merge pull requests. Changes to `main` require an independent approval, fresh review after code changes and resolved review conversations. Include local results and recovery instructions in the pull request.

GitHub Actions is disabled. The [manual workflow](.github/workflows/verify.yml) runs the same local suites. See [local workflow execution](docs/local-checks.md) for instructions. No hosted status check is required.

Keep private integrations, production data, secrets and local agent memory outside the repository. Use synthetic examples in public issues, tests and pull requests.
