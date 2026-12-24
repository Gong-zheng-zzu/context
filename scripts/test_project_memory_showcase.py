import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from start_governance_showcase import SHOWCASE_ACCOUNTS, REPO_ROOT


class ProjectMemoryShowcaseConfigTests(unittest.TestCase):
    def test_four_roles_present_with_expected_scopes(self) -> None:
        by_user = {row[0]: row for row in SHOWCASE_ACCOUNTS}
        self.assertEqual(len(by_user), len(SHOWCASE_ACCOUNTS), "duplicate demo usernames")
        self.assertEqual(by_user["xiaolin"][2:], ("evaluator", "tenant-alpha", "ws-alpha"))
        self.assertEqual(by_user["xiaozhou"][2:], ("evaluator", "tenant-alpha", "ws-alpha"))
        self.assertEqual(by_user["reviewer"][2:], ("security_auditor", "tenant-alpha", "ws-alpha"))
        self.assertEqual(by_user["admB"][2:], ("admin", "tenant-beta", "ws-beta"))
        # Legacy fallback demo accounts remain available.
        for legacy in ("reqA", "appr1", "appr2", "appr3"):
            self.assertIn(legacy, by_user)

    def test_launcher_supports_non_default_binary_and_local_only_storage(self) -> None:
        text = (REPO_ROOT / "scripts" / "start_governance_showcase.py").read_text(encoding="utf-8")
        self.assertIn('"--bin"', text)
        self.assertIn('"MEMORY_GUARD_ENABLED": "false"', text)
        self.assertIn('"TIMELINE_STORAGE_ENABLED": "false"', text)

    def test_saved_d4_d10_evidence_passes_and_is_sanitized(self) -> None:
        path = REPO_ROOT / "docs" / "governance" / "evidence" / "project-memory-d4-d10-e2e.json"
        raw = path.read_text(encoding="utf-8")
        report = json.loads(raw)
        self.assertEqual(report["tier"], "seed")
        self.assertIs(report["claim_eligible"], False)
        self.assertIs(report["model_used"], False)
        self.assertIs(report["ollama_required"], False)
        self.assertTrue(report["all_passed"])
        self.assertEqual(report["passed"], report["total"])
        self.assertEqual(report["passed"], 14)
        self.assertNotEqual(report["restart"]["process_1_pid"], report["restart"]["process_2_pid"])
        self.assertTrue(report["restart"]["same_jwt_secret"])
        self.assertTrue(report["restart"]["same_storage_path"])
        checks = {c["name"]: c for c in report["checks"]}
        t09 = checks["T09_removed_member_old_unexpired_jwt_denied_peers_ok"]
        self.assertEqual(t09["evidence"]["after_revoke_http_codes"], [403, 403])
        self.assertGreater(t09["evidence"]["jwt_exp_remaining_seconds"], 0)
        for forbidden in ("eyJ", "Pass-", "private-diagnostic-note", "sk_test_DEV42", "Authorization"):
            self.assertNotIn(forbidden, raw)


if __name__ == "__main__":
    unittest.main()
