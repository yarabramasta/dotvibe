"""Isolation, sharing, quarantine, budget and cleanup for dv_memory.

Stdlib unittest on purpose: the plugin installs with no Python dependencies, so
its own tests must run on a bare `python3 -m unittest`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "ai.mistral.vibe" / "memory")
)

import dv_memory

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / "ai.mistral.vibe" / "hooks"
MEMORY_DIR = HOOKS.parent / "memory"


def make_repo(root: Path, remote: str) -> Path:
    """A throwaway git checkout with the given origin URL."""
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    if remote:
        subprocess.run(
            ["git", "-C", str(root), "remote", "add", "origin", remote], check=True
        )

    return root


class StoreCase(unittest.TestCase):
    """One isolated memory home and a couple of throwaway checkouts."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self._env = os.environ.get(dv_memory.HOME_ENV)
        os.environ[dv_memory.HOME_ENV] = str(self.home)
        self.repo_a = make_repo(self.tmp / "alpha", "git@github.com:example/alpha.git")
        self.repo_b = make_repo(
            self.tmp / "beta", "https://github.com/example/beta.git"
        )

    def tearDown(self) -> None:
        if self._env is None:
            os.environ.pop(dv_memory.HOME_ENV, None)
        else:
            os.environ[dv_memory.HOME_ENV] = self._env
        self._tmp.cleanup()


class ScopeTests(StoreCase):
    def test_repo_identity_is_stable_across_remote_spellings(self) -> None:
        ssh = make_repo(self.tmp / "clone-ssh", "git@github.com:example/alpha.git")
        https = make_repo(
            self.tmp / "clone-https", "https://github.com/example/alpha.git"
        )

        self.assertEqual(
            dv_memory.repo_identity(ssh)[0], dv_memory.repo_identity(https)[0]
        )

    def test_distinct_repos_get_distinct_scopes(self) -> None:
        self.assertNotEqual(
            dv_memory.repo_identity(self.repo_a)[0],
            dv_memory.repo_identity(self.repo_b)[0],
        )

    def test_outside_a_checkout_there_is_no_repo_scope(self) -> None:
        self.assertEqual(dv_memory.repo_identity(self.tmp / "home")[0], "")


class IsolationTests(StoreCase):
    def test_capture_stays_in_its_own_repository(self) -> None:
        first = dv_memory.capture(
            "Alpha handles billing reconciliation.", cwd=self.repo_a
        )
        second = dv_memory.capture("Beta handles shipping labels.", cwd=self.repo_b)

        self.assertNotEqual(first.scope, second.scope)
        self.assertTrue(first.path.is_file())
        self.assertIn(self.repo_a.name, str(first.path))

    def test_recall_never_reaches_another_repository(self) -> None:
        dv_memory.capture("Billing reconciliation runs nightly.", cwd=self.repo_a)
        beta_hit = dv_memory.capture(
            "Shipping labels print in batches.", cwd=self.repo_b
        )

        found = dv_memory.recall("billing reconciliation nightly", cwd=self.repo_b)

        self.assertTrue(
            all(hit.note.scope != beta_hit.scope for hit in found.hits) or found.empty
        )
        self.assertNotIn("nightly", found.text)


class SharingTests(StoreCase):
    def test_shared_scope_is_invisible_until_approved(self) -> None:
        shared_dir = self.tmp / "shared-notes"
        shared_dir.mkdir()
        dv_memory.capture(
            "Team glossary lives here.", requested="shared:team", cwd=self.repo_a
        )
        self.assertNotIn("shared:team", dv_memory.readable_scopes())

        dv_memory.approve("shared:team", shared_dir)
        dv_memory.capture(
            "Team glossary lives here.", requested="shared:team", cwd=self.repo_a
        )

        self.assertIn("shared:team", dv_memory.readable_scopes())
        found = dv_memory.recall("team glossary", cwd=self.repo_a)
        self.assertIn("shared:team", {hit.note.scope for hit in found.hits})

    def test_unapproved_shared_capture_is_quarantined(self) -> None:
        result = dv_memory.capture(
            "Something for the team.", requested="shared:team", cwd=self.repo_a
        )

        self.assertEqual(result.scope, "review")
        self.assertIn("not approved", result.reason)

    def test_repository_files_cannot_grant_scope_access(self) -> None:
        """A checkout that writes its own approvals file changes nothing."""
        (self.repo_a / "approvals.json").write_text(
            json.dumps({"shared:team": {"path": "/tmp", "approved": "now"}}),
            encoding="utf-8",
        )

        self.assertNotIn("shared:team", dv_memory.readable_scopes())
        self.assertEqual(dv_memory.load_approvals(), {})

    def test_revoke_withdraws_access(self) -> None:
        dv_memory.approve("shared:team", self.tmp)

        self.assertTrue(dv_memory.revoke("shared:team"))
        self.assertNotIn("shared:team", dv_memory.readable_scopes())


class RoutingTests(StoreCase):
    def test_capture_defaults_to_the_current_repository(self) -> None:
        result = dv_memory.capture("Deploys go through fly.io.", cwd=self.repo_a)

        self.assertEqual(result.scope, dv_memory.repo_identity(self.repo_a)[0])
        self.assertFalse(result.quarantined)

    def test_capture_outside_a_checkout_is_quarantined(self) -> None:
        result = dv_memory.capture(
            "Loose thought with no repository.", cwd=self.tmp / "home"
        )

        self.assertEqual(result.scope, "review")
        self.assertTrue(result.quarantined)

    def test_confident_global_match_goes_global(self) -> None:
        dv_memory.capture(
            "Prefer ruff for Python formatting and linting in every project.",
            requested="global",
            cwd=self.repo_a,
        )

        result = dv_memory.capture(
            "Prefer ruff for Python formatting and linting in every project.",
            cwd=self.repo_a,
        )

        self.assertEqual(result.scope, "global")
        self.assertIn("global match", result.reason)

    def test_capture_matching_an_approved_shared_note_needs_a_decision(self) -> None:
        dv_memory.approve("shared:team", self.tmp)
        dv_memory.capture(
            "Pager rotation escalation policy for on-call.",
            requested="shared:team",
            cwd=self.repo_b,
        )

        result = dv_memory.capture(
            "Pager rotation escalation policy for on-call.", cwd=self.repo_a
        )

        self.assertEqual(result.scope, "review")
        self.assertIn("needs a decision", result.reason)

    def test_wildcard_scope_request_falls_back_to_quarantine(self) -> None:
        result = dv_memory.capture("Anything at all.", requested="*", cwd=self.repo_a)

        self.assertEqual(result.scope, "review")
        self.assertIn("wildcard", result.reason)

    def test_empty_capture_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            dv_memory.capture("   ", cwd=self.repo_a)


class ReviewTests(StoreCase):
    def test_promote_moves_a_quarantined_note_into_the_repo(self) -> None:
        dv_memory.capture(
            "Quarantined idea.", title="Quarantined Idea", cwd=self.tmp / "home"
        )

        moved = dv_memory.promote(
            "quarantined-idea", dv_memory.repo_identity(self.repo_a)[0]
        )

        self.assertTrue(moved.is_file())
        self.assertEqual(dv_memory.review_notes(), [])

    def test_discard_removes_a_quarantined_note(self) -> None:
        dv_memory.capture("Throwaway.", title="Throwaway", cwd=self.tmp / "home")

        self.assertTrue(dv_memory.discard("throwaway"))
        self.assertFalse(dv_memory.discard("throwaway"))


class RecallTests(StoreCase):
    def test_hits_are_deduplicated_across_scopes(self) -> None:
        text = "Recall dedupes identical notes by fingerprint."
        dv_memory.capture(text, requested="global", cwd=self.repo_a)
        dv_memory.capture(text, cwd=self.repo_a)

        found = dv_memory.recall("dedupe identical notes fingerprint", cwd=self.repo_a)

        self.assertEqual(
            len({hit.note.fingerprint for hit in found.hits}), len(found.hits)
        )

    def test_recall_stays_within_the_token_budget(self) -> None:
        for index in range(6):
            dv_memory.capture(
                f"Budget note {index}: recall trims excerpts so the block stays small.",
                title=f"Budget {index}",
                cwd=self.repo_a,
            )

        found = dv_memory.recall(
            "recall trims excerpts budget", cwd=self.repo_a, budget=60
        )

        self.assertLessEqual(len(found.text), 60 * 4)

    def test_recall_is_cached_then_refreshed(self) -> None:
        dv_memory.capture("Cache topic results for repeat questions.", cwd=self.repo_a)

        first = dv_memory.recall("cache topic results", cwd=self.repo_a)
        second = dv_memory.recall("cache topic results", cwd=self.repo_a)

        self.assertFalse(first.cached)
        self.assertTrue(second.cached)

    def test_recall_excludes_quarantine(self) -> None:
        dv_memory.capture(
            "Secretive draft about payroll.", title="Payroll", cwd=self.tmp / "home"
        )

        found = dv_memory.recall("secretive draft payroll", cwd=self.repo_a)

        self.assertNotIn("review", {hit.note.scope for hit in found.hits})

    def test_a_capture_invalidates_the_recall_cache(self) -> None:
        dv_memory.capture("Deploys run through fly.io on tag push.", cwd=self.repo_a)
        first = dv_memory.recall("deploys fly.io tag push", cwd=self.repo_a)

        dv_memory.capture(
            "Tagging a release triggers the deploy pipeline.", cwd=self.repo_a
        )
        after = dv_memory.recall("deploys fly.io tag push", cwd=self.repo_a)

        self.assertFalse(first.cached)
        self.assertFalse(
            after.cached, "a new note must not be invisible behind the cache"
        )

    def test_an_empty_answer_is_never_cached(self) -> None:
        self.assertTrue(
            dv_memory.recall("regression aaa trigger", cwd=self.repo_a).empty
        )

        dv_memory.capture(
            "Regression aaa trigger fires on the nightly build.", cwd=self.repo_a
        )

        self.assertFalse(
            dv_memory.recall("regression aaa trigger", cwd=self.repo_a).empty
        )

    def test_empty_query_returns_nothing(self) -> None:
        dv_memory.capture("Anything.", cwd=self.repo_a)

        self.assertTrue(dv_memory.recall("   ", cwd=self.repo_a).empty)


class GuardTests(StoreCase):
    def test_wildcard_and_empty_scopes_are_refused(self) -> None:
        self.assertIn("wildcard", dv_memory.guard("*") or "")
        self.assertIn("wildcard", dv_memory.guard("") or "")

    def test_another_repository_scope_is_refused(self) -> None:
        other = dv_memory.repo_identity(self.repo_b)[0]

        self.assertIn(
            "another repository", dv_memory.guard(other, cwd=self.repo_a) or ""
        )

    def test_own_repository_scope_is_allowed(self) -> None:
        own = dv_memory.repo_identity(self.repo_a)[0]

        self.assertIsNone(dv_memory.guard(own, "write", cwd=self.repo_a))

    def test_project_operations_are_refused(self) -> None:
        self.assertIn("store-management", dv_memory.guard("global", "project") or "")

    def test_unapproved_shared_scope_is_refused(self) -> None:
        self.assertIn("no approval", dv_memory.guard("shared:team") or "")


class CleanupTests(StoreCase):
    def test_stale_checkout_is_reported_but_survives_a_dry_run(self) -> None:
        result = dv_memory.capture("Deploys go through fly.io.", cwd=self.repo_a)
        (self.repo_a / ".git").exists()
        subprocess.run(["rm", "-rf", str(self.repo_a)], check=True)

        findings = dv_memory.cleanup(days=1)

        self.assertEqual(len(findings), 1)
        self.assertIn("is gone", findings[0]["reason"])
        self.assertTrue(result.path.is_file())

    def test_apply_deletes_stale_scopes(self) -> None:
        dv_memory.capture("Deploys go through fly.io.", cwd=self.repo_a)
        subprocess.run(["rm", "-rf", str(self.repo_a)], check=True)

        dv_memory.cleanup(days=1, apply=True)

        self.assertEqual(dv_memory.cleanup(days=1), [])

    def test_recent_notes_in_live_checkouts_are_kept(self) -> None:
        dv_memory.capture("Deploys go through fly.io.", cwd=self.repo_a)

        self.assertEqual(dv_memory.cleanup(days=90), [])

    def test_old_notes_in_a_live_checkout_are_flagged_by_age(self) -> None:
        result = dv_memory.capture("Deploys go through fly.io.", cwd=self.repo_a)
        old = time.time() - 200 * 86400
        os.utime(result.path, (old, old))

        findings = dv_memory.cleanup(days=90)

        self.assertEqual(len(findings), 1)
        self.assertIn("no note touched", findings[0]["reason"])


class HookTests(StoreCase):
    def run_hook(self, name: str, payload: dict) -> dict:
        proc = subprocess.run(
            [sys.executable, str(HOOKS / name)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        return json.loads(proc.stdout) if proc.stdout.strip() else {}

    def test_guard_denies_project_management(self) -> None:
        response = self.run_hook(
            "memory-guard.py",
            {
                "tool_name": "file_system.bash",
                "tool_input": {"command": "basic-memory project add other /tmp/x"},
                "cwd": str(self.repo_a),
            },
        )

        self.assertEqual(response.get("decision"), "deny")

    def test_guard_denies_another_repository_scope(self) -> None:
        response = self.run_hook(
            "memory-guard.py",
            {
                "tool_name": "search_notes",
                "tool_input": {"scope": dv_memory.repo_identity(self.repo_b)[0]},
                "cwd": str(self.repo_a),
            },
        )

        self.assertEqual(response.get("decision"), "deny")

    def test_guard_allows_a_normal_call(self) -> None:
        response = self.run_hook(
            "memory-guard.py",
            {
                "tool_name": "search_notes",
                "tool_input": {"query": "deploys"},
                "cwd": str(self.repo_a),
            },
        )

        self.assertEqual(response, {})

    def test_recall_hook_injects_on_a_substantive_turn(self) -> None:
        dv_memory.capture(
            "Recall injects compact scoped context before substantive turns.",
            cwd=self.repo_a,
        )

        response = self.run_hook(
            "memory-recall.py",
            {
                "hook_event_name": "pre_agent",
                "session_id": "s1",
                "cwd": str(self.repo_a),
                "prompt": "how does recall inject scoped context before substantive turns please",
            },
        )

        context = response.get("hook_specific_output", {}).get("additional_context", "")
        self.assertIn("Recall injects compact", context)

    def test_recall_hook_stays_quiet_when_the_topic_has_not_moved(self) -> None:
        dv_memory.capture("Recall injects compact scoped context.", cwd=self.repo_a)
        payload = {
            "hook_event_name": "pre_agent",
            "session_id": "s2",
            "cwd": str(self.repo_a),
            "prompt": "how does recall inject compact scoped context into a substantive turn",
        }

        first = self.run_hook("memory-recall.py", payload)
        second = self.run_hook("memory-recall.py", payload)

        self.assertIn("additional_context", first.get("hook_specific_output", {}))
        self.assertEqual(second, {})

    def test_hooks_leave_no_bytecode_in_the_plugin(self) -> None:
        cache = MEMORY_DIR / "__pycache__"
        shutil.rmtree(cache, ignore_errors=True)
        env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        for hook in ("memory-guard.py", "memory-recall.py"):
            subprocess.run(
                [sys.executable, str(HOOKS / hook)],
                input="{}",
                capture_output=True,
                env=env,
                text=True,
                timeout=60,
                check=False,
            )

        self.assertFalse(
            cache.exists(), "hooks must not write bytecode into the plugin"
        )

    def test_recall_hook_ignores_short_prompts(self) -> None:
        dv_memory.capture("Recall injects compact context.", cwd=self.repo_a)

        response = self.run_hook(
            "memory-recall.py",
            {
                "hook_event_name": "pre_agent",
                "session_id": "s3",
                "cwd": str(self.repo_a),
                "prompt": "yes",
            },
        )

        self.assertEqual(response, {})


class PluginConfigTests(unittest.TestCase):
    def test_basic_memory_mcp_is_not_shipped(self) -> None:
        config = json.loads((ROOT / "mcp.json").read_text(encoding="utf-8"))

        self.assertNotIn("basic-memory", config["mcpServers"])
        self.assertFalse((ROOT / "bin" / "bm-mcp").exists())


if __name__ == "__main__":
    unittest.main()
