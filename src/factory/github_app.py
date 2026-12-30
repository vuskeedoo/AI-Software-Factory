"""Opt-in CLI publisher. The App can create a PR but has no merge or settings operation."""

import json
import os
import re
import subprocess
from datetime import datetime

import httpx
from pydantic import BaseModel, ConfigDict, Field

from .repository import verify_export
from .store import Conflict


class GitHubTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repository: str = Field(pattern=r"^[a-zA-Z0-9_-]+/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*$")
    repository_id: int = Field(gt=0)
    app: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")


def independent_human(person, author):
    return (
        isinstance(person, dict)
        and person.get("type") == "User"
        and type(person.get("id")) is int
        and person["id"] > 0
        and isinstance(person.get("login"), str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", person["login"]) is not None
        and person["login"].casefold() != author["login"].casefold()
        and person["id"] != author.get("id")
    )


def read_github(path):
    # The maintainer's read session checks settings the PR-only App cannot read.
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "USERPROFILE",
            "HOME",
            "APPDATA",
            "LOCALAPPDATA",
            "GH_CONFIG_DIR",
        }
    }
    result = subprocess.run(
        ["gh", "api", "--hostname", "github.com", path],
        capture_output=True,
        check=True,
        timeout=12,
        env=env,
    )
    return json.loads(result.stdout)


class GitHubApp:
    def __init__(self, target, reader=read_github, transport=None):
        self.target = target
        self.repo = "repos/" + target.repository
        self.read = reader
        self.transport = transport

    def protection(self):
        repo = self.read(self.repo)
        rules = self.read(self.repo + "/branches/main/protection")
        reviews = rules["required_pull_request_reviews"]
        if not (
            repo["id"] == self.target.repository_id
            and repo["full_name"] == self.target.repository
            and repo["default_branch"] == "main"
            and repo["pull_request_creation_policy"] == "collaborators_only"
            and repo["allow_auto_merge"] is False
            and repo["allow_merge_commit"] is True
            and self.read(self.repo + "/actions/permissions")["enabled"] is False
            and rules["enforce_admins"]["enabled"] is True
            and rules["allow_force_pushes"]["enabled"] is False
            and rules["allow_deletions"]["enabled"] is False
            and rules["required_conversation_resolution"]["enabled"] is True
            and type(reviews["required_approving_review_count"]) is int
            and reviews["required_approving_review_count"] >= 1
            and reviews["dismiss_stale_reviews"] is True
            and not any(reviews.get("bypass_pull_request_allowances", {}).values())
        ):
            raise Conflict("Check repository identity, review protection and disabled Actions")
        return reviews["required_approving_review_count"]

    def check_pull(self, item, pr):
        for key, ref in (("head", pr["branch"]), ("base", "main")):
            if item[key]["ref"] != ref or item[key]["repo"]["id"] != self.target.repository_id:
                raise Conflict("Pull request repository or branch changed")
        if (
            item["user"]["login"] != self.target.app + "[bot]"
            or item["head"]["sha"] != pr["head"]
            or item["draft"] is not False
            or item.get("auto_merge")
        ):
            raise Conflict("Unexpected pull request author, commit or state")

    def check_refs(self, pr):
        self.protection()
        for branch, expected in [
            ("main", pr["base"]),
            (pr["branch"].replace("/", "%2F"), pr["head"]),
        ]:
            if self.read(self.repo + "/branches/" + branch)["commit"]["sha"] != expected:
                raise Conflict(
                    "Publish the exact reviewed branch and verify main before opening a PR"
                )

    def open(self, pr, *, guard):
        token = os.environ.get("FACTORY_GITHUB_APP_TOKEN")
        if not token:
            raise Conflict("Provide a short-lived GitHub App installation token to the CLI")
        with httpx.Client(
            base_url="https://api.github.com/",
            transport=self.transport,
            trust_env=False,
            follow_redirects=False,
            timeout=12,
            headers={
                "Authorization": "Bearer " + token,
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        ) as client:
            install = client.get("installation/repositories").raise_for_status().json()
            if (
                install["total_count"] != 1
                or install["repositories"][0]["id"] != self.target.repository_id
            ):
                raise Conflict("Require a single-repository App installation")
            path = self.repo + "/pulls"
            params = {
                "head": self.target.repository.split("/")[0] + ":" + pr["branch"],
                "base": "main",
                "state": "all",
            }
            matches = client.get(path, params=params).raise_for_status().json()
            if not isinstance(matches, list) or len(matches) > 1:
                raise Conflict("Ambiguous previous submission")
            self.check_refs(pr)
            if matches:
                item = matches[0]
            else:
                guard()
                item = (
                    client.post(
                        path,
                        json={
                            "title": "Restrict completed exports to the authenticated tenant",
                            "head": pr["branch"],
                            "base": "main",
                            "maintainer_can_modify": False,
                            "body": "Local synthetic selector verification passed. Review commit `"
                            + pr["head"]
                            + "` against `"
                            + pr["base"]
                            + "`. Revert the change to recover.",
                        },
                    )
                    .raise_for_status()
                    .json()
                )
            self.check_pull(item, pr)
            if (
                item["state"] != "open"
                or item["base"]["sha"] != pr["base"]
                or item.get("merged_at")
            ):
                raise Conflict("Pull request is closed or no longer matches the reviewed base")
            return int(item["number"])

    def verify_reviews(self, item, pr, required):
        reviews = self.read(self.repo + f"/pulls/{pr['number']}/reviews?per_page=100")
        if not isinstance(reviews, list) or len(reviews) >= 100:
            raise Conflict("Cannot establish complete review history")
        merged = datetime.fromisoformat(item["merged_at"])
        # The API lists reviews chronologically. Only the last decisive review per person counts.
        voters = {}
        for review in reviews:
            if review["state"] not in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
                continue
            user = review["user"]
            if isinstance(user, dict) and user.get("type") == "Bot":
                continue
            if not independent_human(user, item["user"]):
                raise Conflict("Invalid reviewer identity")
            if datetime.fromisoformat(review["submitted_at"]) <= merged:
                voters[user["id"]] = (
                    review["state"] == "APPROVED"
                    and review["commit_id"] == pr["head"]
                    and review["author_association"] in ("OWNER", "MEMBER", "COLLABORATOR")
                )
        if sum(voters.values()) < required:
            raise Conflict("Missing independent human approval for the reviewed head")

    def confirm(self, pr):
        required = self.protection()
        item = self.read(self.repo + "/pulls/" + str(pr["number"]))
        self.check_pull(item, pr)
        sha = item["merge_commit_sha"]
        if (
            not item.get("merged_at")
            or item.get("merged") is not True
            or item["state"] != "closed"
            or not re.fullmatch("[0-9a-f]{40}", sha or "")
        ):
            raise Conflict("Waiting for an independent protected merge on GitHub")
        if not independent_human(item.get("merged_by"), item["user"]):
            raise Conflict("Missing independent human merger")
        self.verify_reviews(item, pr, required)
        commit = self.read(self.repo + "/git/commits/" + sha)
        if (
            self.read(self.repo + "/branches/main")["commit"]["sha"] != sha
            or [v["sha"] for v in commit["parents"]] != [pr["base"], pr["head"]]
            or commit["tree"]["sha"] != pr["tree"]
        ):
            raise Conflict("Merged tree or parents differ from the reviewed application")
        return sha


def submit_on_github(store, run, target, *, guard, confirm=False):
    pr = run["delivery"]["pr"]
    verify_export(store, pr, run["code"])
    app = GitHubApp(target)
    try:
        result = app.confirm(pr) if confirm else app.open(pr, guard=guard)
        if confirm:
            guard()
        return result
    except (
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        OSError,
        subprocess.SubprocessError,
        httpx.HTTPError,
    ) as exc:
        raise Conflict(
            "GitHub receipt unavailable. Check refs, permissions and PR status before retrying."
        ) from exc
