# Local workflow execution

The repository safeguards can run directly with Python from the repository root. Run the application suite with `python -m pytest -q tests` in the [prepared environment](../README.md). The manual workflow runs both suites and Ruff.

```sh
python -I -B -m unittest discover -s checks -v
```

To check the [workflow](../.github/workflows/verify.yml) itself on Windows, use PowerShell 7, Python 3.11+, [actionlint](https://github.com/rhysd/actionlint) and [act](https://github.com/nektos/act). The bootstrap used actionlint 1.7.12 and act 0.2.99. Put the executables on your PATH or invoke them by their local paths.

```powershell
actionlint .github/workflows/verify.yml
act workflow_dispatch -W .github/workflows/verify.yml -P windows-latest=-self-hosted --no-cache-server --action-offline-mode --env-file .local/no-env --secret-file .local/no-secrets --var-file .local/no-vars --env "FACTORY_VENV=$((Resolve-Path .venv).Path)"
```

This maps the Windows job to [act's host mode](https://nektosact.com/usage/runners.html). It runs the working tree on your computer without registering a runner with GitHub. A Docker connection warning is possible in this mode. Check for the test results and `Job succeeded`.

**Use a trusted checkout.** Host mode executes commands with your local permissions. Review all workflow and code changes before running them. Use an isolated disposable environment for untrusted code. The commands redirect act's default environment, secrets and variables files to unused paths. They do not isolate the process from its host environment.

The workflow has a manual trigger only. GitHub Actions is disabled at the repository level. The live [settings audit](../checks/repository.py) is separate from the offline tests and requires an authorized maintainer. Local results must be included in review evidence because GitHub does not enforce them as a required status check.
