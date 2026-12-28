"""Run against synthetic GitHub responses, without credentials or network access."""

import unittest
from contextlib import redirect_stderr
from io import StringIO
from unittest.mock import patch

import repository


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.repo = {
            "full_name": "vuskeedoo/AI-Software-Factory",
            "visibility": "public",
            "default_branch": "main",
            "has_pull_requests": True,
            "pull_request_creation_policy": "collaborators_only",
            "allow_auto_merge": False,
        }
        self.actions = {"enabled": False}
        self.reviews = {
            "required_approving_review_count": 1,
            "dismiss_stale_reviews": True,
        }
        self.protection = {
            "required_pull_request_reviews": self.reviews,
            "enforce_admins": {"enabled": True},
            "required_conversation_resolution": {"enabled": True},
            "allow_force_pushes": {"enabled": False},
            "allow_deletions": {"enabled": False},
        }

    def evaluate(self):
        return repository.evaluate(self.repo, self.actions, self.protection)

    def test_expected_configuration(self):
        self.assertEqual(self.evaluate(), [])

    def test_actions_reenabled(self):
        self.actions["enabled"] = True
        self.assertIn("GitHub Actions must be disabled", self.evaluate())

    def test_collaborator_limit_removed(self):
        self.repo["pull_request_creation_policy"] = "all"
        self.assertIn("Only collaborators may open pull requests", self.evaluate())

    def test_approved_pr_required(self):
        for count in (0, None, True, "1"):
            with self.subTest(count=count):
                self.reviews["required_approving_review_count"] = count
                self.assertIn("At least one approval is required", self.evaluate())

    def test_stale_approval_and_automatic_merge(self):
        self.reviews["dismiss_stale_reviews"] = False
        self.repo["allow_auto_merge"] = True
        self.assertCountEqual(self.evaluate(), [
            "Dismiss stale approvals", "Auto-merge must be off",
        ])

    def test_weakened_protection(self):
        for name in ("enforce_admins", "required_conversation_resolution",
                     "allow_force_pushes", "allow_deletions"):
            with self.subTest(name=name):
                current = self.protection[name]["enabled"]
                with patch.dict(self.protection[name], enabled=not current):
                    self.assertTrue(any(name in error for error in self.evaluate()))

    def test_missing_evidence_fails_closed(self):
        for settings in (self.repo, self.actions, self.protection, self.reviews):
            for key in list(settings):
                with self.subTest(key=key), patch.dict(settings):
                    del settings[key]
                    self.assertTrue(self.evaluate())

    def test_unavailable_api_does_not_report_success(self):
        with patch.object(repository, "read_settings", side_effect=OSError):
            with redirect_stderr(StringIO()):
                self.assertEqual(repository.main(), 2)
