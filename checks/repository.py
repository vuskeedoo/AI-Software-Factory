"""Read the canonical repository's settings with gh. Never change them."""

import json
import subprocess
import sys

REPO = "vuskeedoo/AI-Software-Factory"
API_VERSION = "2026-03-10"


def evaluate(repo, actions, protection):
    """Report missing evidence and values that violate the repository policy."""
    reviews = protection.get("required_pull_request_reviews") or {}
    count = reviews.get("required_approving_review_count")
    problems = []
    for condition, message in [
        (repo.get("full_name") == REPO, "Unexpected repository"),
        (repo.get("visibility") == "public", "Repository must be public"),
        (repo.get("default_branch") == "main", "Default branch must be main"),
        (repo.get("has_pull_requests") is True, "Pull requests must be enabled"),
        (repo.get("pull_request_creation_policy") == "collaborators_only",
         "Only collaborators may open pull requests"),
        (repo.get("allow_auto_merge") is False, "Auto-merge must be off"),
        (actions.get("enabled") is False, "GitHub Actions must be disabled"),
        (type(count) is int and count >= 1, "At least one approval is required"),
        (reviews.get("dismiss_stale_reviews") is True, "Dismiss stale approvals"),
    ]:
        if not condition:
            problems.append(message)
    for key, expected in {
        "enforce_admins": True,
        "required_conversation_resolution": True,
        "allow_force_pushes": False,
        "allow_deletions": False,
    }.items():
        if (protection.get(key) or {}).get("enabled") is not expected:
            problems.append(f"Expected {key} to be {expected} on main")
    return problems


def read_settings(path):
    result = subprocess.run(
        ["gh", "api", "--hostname", "github.com", "-H",
         f"X-GitHub-Api-Version: {API_VERSION}", f"repos/{REPO}{path}"],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    data = json.loads(result.stdout)
    if not isinstance(data, dict):
        raise ValueError("Unexpected API response")
    return data


def main():
    try:
        problems = evaluate(
            read_settings(""),
            read_settings("/actions/permissions"),
            read_settings("/branches/main/protection"),
        )
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Could not verify settings ({type(exc).__name__}). "
              "Check gh, authentication and repository administration read access.",
              file=sys.stderr)
        return 2
    for problem in problems:
        print(f"FAIL: {problem}", file=sys.stderr)
    if problems:
        return 1
    print(f"Verified {REPO}: public, collaborator PRs, Actions off, main protected.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
