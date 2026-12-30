"""Exercise API contracts without GitHub, clusters, accounts, or real credentials."""

import json
import sqlite3
from dataclasses import asdict
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

from factory import delivery_config, deployments
from factory.api import process_waiting
from factory.delivery import Delivery
from factory.github_app import GitHubApp, GitHubTarget
from factory.store import Conflict, fingerprint


def permit():
    pass


def expired():
    raise Conflict("Approval expired during preflight")


@pytest.mark.parametrize("value", ["*", 'W/"etag"', "bare", '"one", "two"', '""'])
def test_require_one_strong_etag(value):
    def get(request):
        assert request.method == "GET"
        return httpx.Response(
            200, headers={"ETag": value}, json={"release": {}, "operation": "empty"}
        )

    with (
        httpx.Client(
            base_url="https://synthetic.invalid", transport=httpx.MockTransport(get)
        ) as client,
        pytest.raises(Conflict, match="strong"),
    ):
        deployments.inspect_slot(deployments.Enterprise(client, "documents", "dev"))


def test_reserved_empty_receipt_cannot_hide_a_release():
    slot = deployments.Slot("1", deployments.release("empty", {"file": "present"}), "empty")
    with pytest.raises(Conflict, match="Unknown"):
        deployments.inspect_slot(SimpleNamespace(read=lambda: slot))


@pytest.mark.parametrize("when", ["health", "guard", "read_timeout"])
def test_version_change_during_final_checks_holds_receipt(monkeypatch, when):
    service = Delivery(None)
    release = deployments.release("new", {"x": "synthetic"})
    run = {"delivery": {"artifact": release["artifact"]}}
    pending = {
        "before": asdict(deployments.Slot("1", {})),
        "action": "dev",
        "revision": "new",
        "release": release,
    }
    slot = deployments.Slot("2", release, "new")

    def drift():
        nonlocal slot
        slot = deployments.Slot("3", release, "new")

    def timeout():
        raise httpx.ReadTimeout("lost last read")

    def health(_):
        if when == "health":
            drift()
        if when == "read_timeout":
            provider.read = timeout
        return True

    provider = SimpleNamespace(read=lambda: slot, healthy=health)
    monkeypatch.setattr(service, "provider", lambda *_: provider)
    guard = drift if when == "guard" else permit
    assert service._deploy(None, run, delivery_config.Profile(), pending, guard) == "held"
    assert pending["observation"]["version"] == "2"
    provider.read = lambda: slot
    drift()
    with pytest.raises(Conflict, match="Observed"):
        service._deploy(None, run, delivery_config.Profile(), pending, permit)


def test_poll_recovers_after_sqlite_busy(store, monkeypatch):
    def busy():
        exc = sqlite3.OperationalError("busy")
        exc.sqlite_errorcode = sqlite3.SQLITE_BUSY
        raise OperationalError("claim", (), exc)

    worked = []
    worker = SimpleNamespace(work=worked.append)
    monkeypatch.setattr(store, "waiting", busy)
    process_waiting(store, worker)
    monkeypatch.setattr(store, "waiting", lambda: "next")
    process_waiting(store, worker)
    assert worked == ["next"]


@pytest.mark.parametrize("malformed", ["false", 1, None])
def test_untrusted_health_and_unmatched_prior_receipt(malformed):
    provider = SimpleNamespace(healthy=lambda slot: malformed)
    slot = deployments.Slot("1", {})
    with pytest.raises(Conflict, match="health"):
        deployments.checked_health(provider, slot)
    for data in ({}, deployments.release("initial", {"document": "synthetic"})):
        provider.read = lambda data=data: deployments.Slot("2", data, "unrelated")
        with pytest.raises(Conflict, match="Unknown"):
            deployments.inspect_slot(provider)


@pytest.mark.parametrize(
    "report",
    [
        {"result": [{"expressions": [{"value": True}]}]},
        {"result": [{"expressions": [{"value": True, "text": "some.other.policy"}]}]},
        {"result": [{"expressions": {"value": True}}]},
        {"result": None},
        {"errors": None},
    ],
)
def test_invalid_delivery_policy_evidence(monkeypatch, report):
    monkeypatch.setattr(delivery_config.gates, "_json", lambda *_: (report, 0))
    with pytest.raises(Conflict, match="policy"):
        delivery_config.authorize({"model": "fixture"}, "approve", "local")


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
        "allow_merge_commit": True,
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
    approval = {
        "state": "APPROVED",
        "user": {"id": 8, "type": "User", "login": "maintainer"},
        "commit_id": pr["head"],
        "author_association": "OWNER",
        "submitted_at": "2025-12-31T23:50:00Z",
    }
    refs = {
        "": repo,
        "/branches/main/protection": rules,
        "/actions/permissions": {"enabled": False},
        "/branches/main": main,
        "/branches/factory%2Ftest": {"commit": {"sha": pr["head"]}},
        "/pulls/7": item,
        "/pulls/7/reviews?per_page=100": [approval],
        "/git/commits/" + sha: commit,
    }

    def read(path):
        assert path.startswith("repos/demo/application")
        return refs[path.removeprefix("repos/demo/application")]

    matches = []
    drift = False
    install = {"total_count": 1, "repositories": [repo]}

    def handle(request):
        assert request.url.host == "api.github.com"
        assert request.headers["authorization"] == "Bearer ephemeral"
        if request.url.path == "/installation/repositories":
            return httpx.Response(200, json=install)
        assert request.url.path == "/repos/demo/application/pulls"
        if request.method == "GET":
            if drift:
                main["commit"]["sha"] = "changed"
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
                app.open(pr, guard=permit)
    drift = True
    with pytest.raises(Conflict, match="exact reviewed branch"):
        app.open(pr, guard=permit)
    drift = False
    main["commit"]["sha"] = pr["base"]
    with pytest.raises(Conflict, match="expired"):
        app.open(pr, guard=expired)
    assert not matches
    with pytest.raises(httpx.ReadTimeout):
        app.open(pr, guard=permit)
    pr["number"] = app.open(pr, guard=permit)
    assert pr["number"] == 7 and len(matches) == 1
    with pytest.raises(Conflict, match="Waiting"):
        app.confirm(pr)
    item["state"] = "closed"
    with pytest.raises(Conflict, match="closed"):
        app.open(pr, guard=permit)
    main["commit"]["sha"] = sha
    item.update(
        merged=True,
        merged_at="2026-01-01T00:00:00Z",
        merge_commit_sha=sha,
        merged_by={"id": 8, "login": "maintainer", "type": "User"},
    )
    assert app.confirm(pr) == sha
    for obj, key, value in [
        (commit, "parents", [{"sha": pr["head"]}]),
        (commit["tree"], "sha", "different"),
        (item["user"], "login", "other"),
        (main["commit"], "sha", pr["base"]),
        (approval, "state", "DISMISSED"),
        (approval, "commit_id", pr["base"]),
        (approval, "submitted_at", "2026-01-02T00:00:00Z"),
        (approval["user"], "type", "Bot"),
        (approval["user"], "id", None),
        (approval["user"], "id", True),
        (approval["user"], "login", " "),
        (approval["user"], "login", ""),
        (approval["user"], "login", item["user"]["login"]),
        (item["merged_by"], "id", -1),
        (item["merged_by"], "type", "Bot"),
        (item, "merged_by", None),
        (refs, "/pulls/7/reviews?per_page=100", []),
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
    key = "a" * 64
    desired = {"operation": key, "files": files, "artifact": fingerprint(files)}
    old = {**desired, "operation": "old"}
    state = [old]
    receipts = ["old"]
    report = {"stale": False}

    def handle(request):
        current = state[-1]
        version = str(len(state))
        if request.url.path == path + ("-health" if kube else "/health"):
            healthy = not failure or current == old
            operation = "delayed" if report["stale"] else receipts[-1]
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
                        "data": {"release": json.dumps(current), "factoryOperation": receipts[-1]},
                    },
                )
            return httpx.Response(
                200,
                headers={"ETag": '"' + version + '"'},
                json={"release": current, "operation": receipts[-1]},
            )
        body = json.loads(request.content)
        if kube:
            assert request.method == "PATCH" and body["metadata"]["resourceVersion"] == version
            assert request.headers["Content-Type"] == "application/merge-patch+json"
            state.append(json.loads(body["data"]["release"]))
            receipts.append(body["data"]["factoryOperation"])
        else:
            assert request.method == "PUT" and request.headers["If-Match"] == '"' + version + '"'
            assert request.headers["Idempotency-Key"] == (
                key if current == old else key + "-rollback"
            )
            state.append(body["release"])
            receipts.append(request.headers["Idempotency-Key"])
        if len(state) == 2:
            raise httpx.ReadTimeout("lost install acknowledgement")
        return httpx.Response(200)

    with httpx.Client(
        base_url="https://synthetic.invalid", transport=httpx.MockTransport(handle)
    ) as client:
        provider = kind(client, "documents", "test-dev")
        pending = {"before": asdict(provider.read())}
        with pytest.raises(Conflict, match="expired"):
            deployments.reconcile(provider, pending, desired, guard=expired)
        state.append(old)
        with pytest.raises(Conflict, match="Unknown"):
            deployments.reconcile(provider, pending, desired, guard=permit)
        state.pop()
        with pytest.raises(httpx.ReadTimeout):
            deployments.reconcile(provider, pending, desired, guard=permit)
        report["stale"] = True
        with pytest.raises(Conflict, match="Waiting"):
            deployments.reconcile(provider, pending, desired, guard=expired)
        assert state == [old, desired]
        report["stale"] = False
        outcome = deployments.reconcile(provider, pending, desired, guard=expired)
        if failure:
            assert outcome == "rollback_required" and pending["failed"]["operation"] == key
            # An interruption followed by a green report must never revive a failed release.
            failure = False
            outcome = deployments.reconcile(provider, pending, desired, guard=permit)
            assert deployments.reconcile(provider, pending, desired, guard=expired) == "rolled_back"
            receipts[-1] = "unrelated"
            with pytest.raises(Conflict, match="Unknown"):
                deployments.reconcile(provider, pending, desired, guard=permit)
            failure = True
        assert outcome == ("rolled_back" if failure else "healthy")
        assert state == ([old, desired, old] if failure else [old, desired])
        state.append({**desired, "operation": "another"})
        with pytest.raises(Conflict, match="Unknown|Observed"):
            deployments.reconcile(provider, pending, desired, guard=permit)
        assert state[-1]["operation"] == "another"


def test_external_targets_fail_closed():
    dest = {stage: {"provider": "enterprise", "account": stage} for stage in delivery_config.STAGES}
    with pytest.raises(ValidationError, match="protected"):
        delivery_config.Profile(destinations=dest)
    with pytest.raises(ValidationError, match="distinct"):
        delivery_config.Profile(destinations={k: {"account": "same"} for k in dest})
    with pytest.raises(Conflict, match="fixture"):
        delivery_config.authorize({"model": "fixture"}, "publish", "github")
