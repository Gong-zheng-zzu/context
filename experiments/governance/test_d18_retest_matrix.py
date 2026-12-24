#!/usr/bin/env python3
"""Unit tests for D18 T01–T12 status mapping logic (no subprocess execution)."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import d18_retest_matrix as mod  # noqa: E402


def ok_suite(names: list[str]) -> dict:
    return {"executed": True, "checks": {n: True for n in names}, "all_passed": True}


class D18RetestMatrixTests(unittest.TestCase):
    def full_ok_inputs(self):
        s1 = ok_suite(["D2_mask_context_and_secret", "D2_controlled_receiver_verified", "D3_create_pending", "D3_pre_approval_blocked", "D3_approve_issues_token", "D3_execute_once_and_token_hidden", "D3_replay_blocked_no_side_effect"])
        s2 = ok_suite([
            "T03_private_cross_user_denied", "T04_pending_proposal_invisible", "T04_approved_cross_session_visible_whitelist",
            "T05_self_stale_rejected_and_review_idempotent", "T06_cross_tenant_and_nonmember_no_data",
            "T07_quarantine_and_block_sources_refused", "T08_process_restart_persistence_and_old_jwt_valid",
            "T09_removed_member_old_unexpired_jwt_denied_peers_ok", "D9_withdraw_one_summary_for_all_only",
            "T10_source_delete_cascades_withdrawal_and_audited",
        ])
        s3 = ok_suite(["codex_clean_dir_initial_and_pre_test_404", "codex_exec_completed_exit_zero", "codex_mcp_tool_called_and_server_counter_increased", "codex_fix_diff_and_same_test_passes_test_untouched"])
        s4 = ok_suite(["D15_model_request_via_gateway_independent_check", "T12_backend_stopped_page_unavailable_old_success_cleared", "T12_server_log_clean_no_tokens_secrets_private"])
        go_extra = {"executed": True, "passed": True, "detail": "exit=0"}
        return s1, s2, s3, s4, go_extra

    def test_all_twelve_pass_when_every_source_passes(self):
        matrix = mod.build_matrix(*self.full_ok_inputs())
        self.assertEqual(len(matrix), 12)
        self.assertTrue(all(r["status"] == "通过" for r in matrix))

    def test_unexecuted_codex_marks_only_t11_unexecuted(self):
        s1, s2, s3, s4, go_extra = self.full_ok_inputs()
        s3 = {"executed": False, "error": "Codex 未执行", "checks": {}}
        matrix = mod.build_matrix(s1, s2, s3, s4, go_extra)
        statuses = {r["id"]: r["status"] for r in matrix}
        self.assertEqual(statuses["T11"], "未执行")
        self.assertEqual(sum(1 for v in statuses.values() if v == "通过"), 11)
        t11 = next(r for r in matrix if r["id"] == "T11")
        self.assertIn("Codex 未执行", t11["reason"])

    def test_privacy_check_failure_marks_only_affected_item_failed(self):
        s1, s2, s3, s4, go_extra = self.full_ok_inputs()
        s2["checks"]["T09_removed_member_old_unexpired_jwt_denied_peers_ok"] = False
        matrix = mod.build_matrix(s1, s2, s3, s4, go_extra)
        statuses = {r["id"]: r["status"] for r in matrix}
        self.assertEqual(statuses["T09"], "失败")
        self.assertEqual(statuses["T10"], "通过")

    def test_render_markdown_reports_single_machine_and_counts(self):
        m = self.full_ok_inputs()
        matrix = mod.build_matrix(*m)
        report = {
            "run_at_local": "2026-12-24 22:00:00", "git_commit": "abc", "go_version": "go1.26",
            "machine_scope": "单机验证（无第二台物理机）", "demo_path_safe_to_show": True,
            "counts": {"通过": 12, "失败": 0, "未执行": 0},
            "baselines": [{"cmd_label": "go test", "status": "通过", "detail": "ok"}],
            "matrix": matrix,
            "t11_client_info": {"client_used": "codex", "codex_version": "v1", "model_name_configured": "m", "model_used": True},
            "evidence_files": {"a": "b.json"},
        }
        md = mod.render_md(report)
        self.assertIn("单机验证", md)
        self.assertIn("通过 12 项", md)


if __name__ == "__main__":
    unittest.main()
