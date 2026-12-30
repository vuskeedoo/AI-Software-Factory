"""Exercise API contracts without GitHub, clusters, accounts, or real credentials."""

import json
from dataclasses import asdict

import httpx
import pytest
from pydantic import ValidationError

from factory import delivery_config, deployments
from factory.github_app import GitHubApp, GitHubTarget
from factory.store import Conflict, fingerprint


def test_application_pr_protection_and_exact_merge(monkeypatch):
    target = GitHubTarget(repository="demo/application", repository_id=5, app="review-only")
    pr = {"branch": "factory/test", "head": "a" * 40, "base": "b" * 40, "tree": "c" * 40}
    sha = "d" * 40
    repo = {
        "id": 5,
        "full_name": target.repository,
        "default_branch": "main",
        "pull_request_creation_policy": "collaborators_only",
        "allow_auto_merge": False,
    }
    reviews = {"required_approving_review_count": 1, "dismiss_stale_reviews": True}
    rules = {
        "enforce_admins": {"enabled": True},
        "allow_force_pushes": {"enabled": False},
        "allow_deletions": {"enabled": False},
        "required_conversation_resolution": {"enabled": True},
        "required_pull_request_reviews": reviews,
    }
    item = {
        "number": 7,
        "user": {"login": "review-only[bot]"},
        "draft": False,
        "state": "open",
        "head": {"repo": repo, "ref": pr["branch"], "sha": pr["head"]},
        "base": {"repo": repo, "ref": "main", "sha": pr["base"]},
        "merged_at": None,
        "merge_commit_sha": None,
    }
    commit = {"tree": {"sha": pr["tree"]}, "parents": [{"sha": pr["base"]}, {"sha": pr["head"]}]}
    main = {"commit": {"sha": pr["base"]}}
    refs = {
        "": repo,
        "/branches/main/protection": rules,
        "/actions/permissions": {"enabled": False},
        "/branches/main": main,
        "/branches/factory%2Ftest": {"commit": {"sha": pr["head"]}},
        "/pulls/7": item,
        "/git/commits/" + sha: commit,
    }

    def read(path):
        assert path.startswith("repos/demo/application")
        return refs[path.removeprefix("repos/demo/application")]

    matches = []
    install = {"total_count": 1, "repositories": [repo]}

    def handle(request):
        assert request.url.host == "api.github.com"
        assert request.headers["authorization"] == "Bearer ephemeral"
        if request.url.path == "/installation/repositories":
            return httpx.Response(200, json=install)
        assert request.url.path == "/repos/demo/application/pulls"
        if request.method == "GET":
            assert dict(request.url.params) == {
                "head": "demo:factory/test",
                "state": "all",
                "base": "main",
            }
            return httpx.Response(200, json=matches)
        assert request.method == "POST" and not matches
        body = json.loads(request.content)
        assert body["head"] == pr["branch"] and body["base"] == "main"
        assert pr["head"] in body["body"] and "ephemeral" not in body["body"]
        matches.append(item)
        raise httpx.ReadTimeout("simulated lost response")

    app = GitHubApp(target, read, httpx.MockTransport(handle))
    monkeypatch.setenv("FACTORY_GITHUB_APP_TOKEN", "ephemeral")
    for obj, key, value in [
        (reviews, "dismiss_stale_reviews", False),
        (reviews, "required_approving_review_count", 0),
        (rules["enforce_admins"], "enabled", False),
        (repo, "id", 6),
        (refs["/actions/permissions"], "enabled", True),
        (repo, "allow_auto_merge", True),
        (refs["/branches/factory%2Ftest"]["commit"], "sha", "unexpected"),
        (install, "total_count", 2),
    ]:
        with monkeypatch.context() as patch:
            patch.setitem(obj, key, value)
            with pytest.raises(Conflict):
                app.open(pr)
    assert not matches
    with pytest.raises(httpx.ReadTimeout):
        app.open(pr)
    pr["number"] = app.open(pr)
    assert pr["number"] == 7 and len(matches) == 1
    with pytest.raises(Conflict, match="Waiting"):
        app.confirm(pr)
    item["state"] = "closed"
    with pytest.raises(Conflict, match="closed"):
        app.open(pr)
    main["commit"]["sha"] = sha
    item.update(merged_at="2026-01-01T00:00:00Z", merge_commit_sha=sha)
    assert app.confirm(pr) == sha
    for obj, key, value in [
        (commit, "parents", [{"sha": pr["head"]}]),
        (commit["tree"], "sha", "different"),
        (item["user"], "login", "other"),
        (main["commit"], "sha", pr["base"]),
    ]:
        with monkeypatch.context() as patch:
            patch.setitem(obj, key, value)
            with pytest.raises(Conflict):
                app.confirm(pr)


@pytest.mark.parametrize("kind", [deployments.Kubernetes, deployments.Enterprise])
@pytest.mark.parametrize("failure", [False, True])
def test_release_cas_lost_response_and_rollback(kind, failure):
    kube = kind is deployments.Kubernetes
    path = (
        "/api/v1/namespaces/test-dev/configmaps/documents"
        if kube
        else "/accounts/test-dev/projects/documents/release"
    )
    files = {"sample": "bounded"}
    desired = {"operation": "new", "files": files, "artifact": fingerprint(files)}
    old = {**desired, "operation": "old"}
    state = [old]
    report = {"stale": False}

    def handle(request):
        current = state[-1]
        version = str(len(state))
        if request.url.path == path + ("-health" if kube else "/health"):
            healthy = not failure or current == old
            operation = "delayed" if report["stale"] else current["operation"]
            if kube:
                return httpx.Response(
                    200, json={"data": {"ready": str(healthy).lower(), "operation": operation}}
                )
            return httpx.Response(200, json={"healthy": healthy, "operation": operation})
        assert request.url.path == path
        if request.method == "GET":
            if kube:
                return httpx.Response(
                    200,
                    json={
                        "metadata": {"resourceVersion": version},
                        "data": {"release": json.dumps(current)},
                    },
                )
            return httpx.Response(
                200, headers={"ETag": '"' + version + '"'}, json={"release": current}
            )
        body = json.loads(request.content)
        if kube:
            assert request.method == "PATCH" and body["metadata"]["resourceVersion"] == version
            assert request.headers["Content-Type"] == "application/merge-patch+json"
            state.append(json.loads(body["data"]["release"]))
        else:
            assert request.method == "PUT" and request.headers["If-Match"] == '"' + version + '"'
            assert request.headers["Idempotency-Key"] == (
                "new" if current == old else "new-rollback"
            )
            state.append(body["release"])
        if len(state) == 2:
            raise httpx.ReadTimeout("lost install acknowledgement")
        return httpx.Response(200)

    with httpx.Client(
        base_url="https://synthetic.invalid", transport=httpx.MockTransport(handle)
    ) as client:
        provider = kind(client, "documents", "test-dev")
        pending = {"before": asdict(provider.read())}
        with pytest.raises(Conflict, match="expired"):
            deployments.reconcile(provider, pending, desired, can_install=False)
        with pytest.raises(httpx.ReadTimeout):
            deployments.reconcile(provider, pending, desired, can_install=True)
        report["stale"] = True
        with pytest.raises(Conflict, match="Waiting"):
            deployments.reconcile(provider, pending, desired, can_install=False)
        assert state == [old, desired]
        report["stale"] = False
        outcome = deployments.reconcile(provider, pending, desired, can_install=False)
        assert outcome == ("rolled_back" if failure else "healthy")
        assert state == ([old, desired, old] if failure else [old, desired])
        state.append({**desired, "operation": "another"})
        with pytest.raises(Conflict, match="Unknown"):
            deployments.reconcile(provider, pending, desired, can_install=True)
        assert state[-1]["operation"] == "another"


def test_external_targets_fail_closed():
    dest = {stage: {"provider": "enterprise", "account": stage} for stage in delivery_config.STAGES}
    with pytest.raises(ValidationError, match="protected"):
        delivery_config.Profile(destinations=dest)
    with pytest.raises(ValidationError, match="distinct"):
        delivery_config.Profile(destinations={k: {"account": "same"} for k in dest})
    with pytest.raises(Conflict, match="fixture"):
        delivery_config.authorize({"model": "fixture"}, "publish", "github")
