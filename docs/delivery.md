# Review and delivery

Run the [local build](local-factory.md) first. A specification approval permits planning. A plan approval permits work in the isolated sample. Neither authorizes publication, merging or deployment. The agents stop at `review_ready` or `fixture_verified`. The operator owns all later steps. The default profile stays on this workstation.

## Walk through a decision

Open **Reviews** and select the run. Compare the work item, Git diff, failing control, passing candidate, Checkov and Trivy reports, OPA verdict and reviewer handoff. The workspace diff includes the work item. Only the selector change goes into the application PR. Check the application base, artifact digest and all three destinations.

| Decision | Result |
| --- | --- |
| Request changes | Enter a reason. In this sample the request reverses which predicate runs first. The engineer receives your note and the requested order. Both tenant and completion checks must pass. The platform, scanner, QA, verification and review steps repeat on a new commit. Inspect the new diff before deciding again. |
| Reject | Enter a reason. The run ends with its evidence intact. |
| Approve | Stage one commit on a private application branch. A local PR is a review record backed by that branch. With GitHub configured, publication waits for the owner CLI. |
| Merge local PR | Update only the private mirror's main ref after a separate decision. The original run and mapped checkout stay unchanged. |
| Deploy to dev, Promote to stage, Promote to prod | Confirm one environment at a time. The operator must check its provider and account. Each step verifies the earlier installations and the same release digest. |
| Save lesson | Review the proposed text after success or verified rollback. Saving requires an explicit decision on the verified outcome, proposed text and active project sources. The rule has a one-year lifetime. Inspect or retire it in **Project memory**. Future runs receive context only. |

Other implementation requests require a revised scope and a new run. The repair budget includes both failed checks and requested revisions. The default maximum is three. A scripted run cannot publish or use a remote destination. With a GitHub profile it can still receive local change requests or be rejected. On a single workstation the operator plays each human role. Independent GitHub review is a separate control.

### CLI and API

Inspect the run and current action set before **each** decision. Use the full hash for that action from `actions`. A decision expires at the next hour. Reload after a stale decision. Do not reuse a saved command.

```powershell
factory status <run-id>
factory delivery <run-id>
factory delivery <run-id> changes <changes-revision> --reason "Check completion first. Keep tenant isolation."
factory delivery <run-id>
factory delivery <run-id> approve <approve-revision>
```

Repeat the inspection and decision for `merge`, `dev`, `stage`, `prod` and optionally `lesson`. To decline a change use `reject` with `--reason`. Use `factory logs <run-id>` for timestamps. The run's `delivery` record holds decisions, actor IDs, policy digests, PR refs, pending operations and receipts. The operator API uses GET and POST on `/api/runs/{id}/delivery`. POST accepts only `action`, `revision` and an optional `reason`. It requires the operator session, same-origin requests and the `X-Factory: local` header. GitHub operations are CLI-only. Guests can only view the synthetic replay.

## Map a compatible application

By default the factory uses the seeded repository. To target a trusted synthetic checkout, create `delivery.json` in your private factory home **outside Git** before reviewing the change. Use an absolute local path. Only committed objects on local `main` are read. The mapped regular file must contain the exact UTF-8 baseline from `factory.workspace.seed()["selector.py"]`. The rest of the application is preserved. Uncommitted edits stay in the checkout. The factory never checks out or executes application code. Verification covers only the sample service and selector. Require separate application integration tests before real use.

```json
{
  "documents": {
    "application": {"path": "C:/synthetic/document-service", "selector": "app/selector.py"},
    "destinations": {
      "dev": {"provider": "local", "account": "demo-dev"},
      "stage": {"provider": "local", "account": "demo-stage"},
      "prod": {"provider": "local", "account": "demo-prod"}
    }
  }
}
```

Unmapped projects use the local defaults. Require three distinct accounts. A changed profile, policy, source before submission, reviewed file, scan input or inactive memory source blocks advancement. If live checks fail, the dashboard shows the saved decision history and disables actions. Start a fresh build if evidence has expired. The factory never silently redirects an approved change.

## Optional GitHub App

Use an authorized synthetic repository. Add a `github` object to its project profile with `repository` (owner/name), `repository_id` (numeric) and `app` (App slug without the bot suffix). Use an App installed only on that repository with metadata read and pull requests write. Keep the signing key in the trusted credential service. A separate authenticated maintainer session in GitHub CLI must be able to read settings, Actions permissions, branches, commits and PRs. Use protected main, required fresh reviews including administrators, required conversation resolution, collaborator-only PRs, merge commits enabled, disabled force push, branch deletion, auto-merge and Actions. The factory has no GitHub approval, merge or settings operation.

1. Approve locally. Inspect `delivery.pr` in the run. The private bare Git copy is `<factory-home>/exports/<branch-without-factory-prefix>.git`. Compare `git -C <mirror> diff <base> <head>` to the intended selector change.
2. A separately authorized publisher can push exactly `git -C <mirror> push <trusted-remote-url> <head>:refs/heads/<branch>`. Verify the URL, branch and SHA first. Keep push credentials separate from the App. Never push the run workspace or use a force push.
3. Supply a short-lived installation token as `FACTORY_GITHUB_APP_TOKEN` only to the owner CLI process for `factory delivery <run-id> publish <publish-revision>`. Use a secret injector. Keep tokens out of the profile, command line, server environment and logs. The [PR adapter](https://docs.github.com/en/rest/pulls/pulls#create-a-pull-request) checks the installation scope and reuses a matching App-authored open PR on retry.
4. An independent human reviews and merges on GitHub. Confirmation requires an identifiable human merger. After that, inspect the current decision and run `factory delivery <run-id> confirm <confirm-revision>`. Confirmation requires independent human approvals on the reviewed commit before merge. Dismissed, bot and wrong-commit reviews cannot count. A history of 100 or more reviews needs manual reconciliation. Only an exact two-parent merge with the reviewed tree at the tip of main qualifies. Squash, rebase, changed base or later commits require a new review. Confirming never performs a merge.

## Deployment adapters

The artifact hashes the exact synthetic selector, service and manifest. It excludes private notes and unrelated application files. Local targets save a copy in SQLite. Health checks compare the stored bytes to the expected digest, trusted files and safe predicate combinations without executing them. The [qualification drill](local-factory.md#restore-drill) also runs the installed dev selector in the isolated guest.

Remote targets require the protected GitHub path and a trusted host integration. There is no default network client. Supply factories keyed by `(provider, account)` to `app_for(store, providers=...)` or `Delivery(store, providers=...)`. Each receives the project and account and returns a `Provider` from [deployments.py](../src/factory/deployments.py). Use one pinned HTTPS endpoint and least-privilege identity per account, short timeouts, no redirects, no ambient proxies and independent health reporting. The single-operator profile serializes writes. Other writers may need to retry during long checks. The stock CLI cannot install a remote release. Perform those decisions through the configured operator service.

- **kubernetes** updates the `release` and `factoryOperation` data keys of an existing dedicated ConfigMap named after the project in the account namespace. Use the configured client for that account's cluster. Writes require the observed resource version. A separate controller must consume this payload and update `<project>-health` with the observed `operation` and string `ready`. The adapter does not install controllers or run arbitrary manifests.
- **enterprise** reads and writes `/accounts/{account}/projects/{project}/release` using a single strong quoted ETag, If-Match and Idempotency-Key. PUT supplies `release`. GET returns `release` and `operation` from the last accepted Idempotency-Key. The `/health` child returns the observed `operation` and boolean `healthy`.

Initialize an empty slot with an empty release object and `empty` as its last operation. Report health for the latest write operation, including the new operation ending in `-rollback` after restoration. The embedded release retains its original ID. Otherwise the release holds `operation`, `artifact` and `files`. These adapters were designed for synthetic contract tests. Validate identity, availability, integration checks and recovery separately in an authorized environment.

## Interruption and rollback

The factory persists the intended operation and previous slot before writing. After a timeout, inspect the target and reopen the review. Authorize a retry only for the same operation. The factory checks the existing result before writing again. A matching negative health report records a mandatory rollback before the conditional restore of the prior release, including an empty slot. Only a matching rollback receipt and fresh health report can close the operation. An unanswered deployment can be inspected even if its forward checks have expired. Failed health requires restoration of the saved payload. Every write, including restoration, requires the pinned destination, policy, operator and current authorization. Renew an expired decision before retrying. A matching healthy report is retained as an observation if a forward check fails. It does not count as permission to advance. A change to the observed version blocks promotion even if the bytes match. Stale forward scans block a new installation or promotion. They do not prevent the exact restoration or saving a verified outcome as a lesson. A verified rollback ends promotion. A missing report, unexpected revision, changed destination or uncertain rollback stops the run for reconciliation. Do not overwrite the target or discard the pending record. Resolve conflicting external state with the platform owner first.

For backup, stop writers and protect a consistent copy of the database, `runs`, `exports` and any private profile. Keep credentials separate. Restore to a private location, reconcile pending operations against the target, validate the Git refs and retire stale access before resuming. A local restore cannot undo an external PR, merge or deployment. Use the target's approved revert process for those changes.
