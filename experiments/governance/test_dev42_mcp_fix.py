#!/usr/bin/env python3
"""Unit tests for the deterministic route extraction/patch helpers used in D13."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dev42_mcp_fix_e2e import (
    AUTH_CLIENT_TEMPLATE,
    LEGACY_PATH,
    NEW_PATH,
    QUERY_TEXT,
    apply_route_patch,
    extract_route_change,
)


class Dev42PatchHelperTests(unittest.TestCase):
    def test_extract_route_change_from_approved_summary_shape(self):
        summary = (
            f"DEV-42 {QUERY_TEXT}：客户端仍请求已下线的旧路径 {LEGACY_PATH} 导致返回 404；"
            f"服务端登录路由已迁移到 {NEW_PATH}。修复方法：把登录请求路径从 {LEGACY_PATH} 改为 {NEW_PATH}。"
        )
        self.assertEqual(extract_route_change(summary), NEW_PATH)

    def test_extract_rejects_ambiguous_or_missing_paths(self):
        with self.assertRaises(ValueError):
            extract_route_change(f"old {LEGACY_PATH} and two options /api/v1/auth/token and /api/v1/auth/session")
        with self.assertRaises(ValueError):
            extract_route_change(f"only new path {NEW_PATH} mentioned")

    def test_apply_route_patch_updates_only_login_path_once(self):
        patched = apply_route_patch(AUTH_CLIENT_TEMPLATE, LEGACY_PATH, NEW_PATH)
        self.assertIn(f'LOGIN_PATH = "{NEW_PATH}"', patched)
        self.assertNotIn(f'LOGIN_PATH = "{LEGACY_PATH}"', patched)
        self.assertIn("def perform_login", patched)
        with self.assertRaises(ValueError):
            apply_route_patch("x = 1", LEGACY_PATH, NEW_PATH)

    def test_seed_template_starts_broken_on_legacy_path(self):
        self.assertIn(f'LOGIN_PATH = "{LEGACY_PATH}"', AUTH_CLIENT_TEMPLATE)
        self.assertNotIn(f'LOGIN_PATH = "{NEW_PATH}"', AUTH_CLIENT_TEMPLATE)

    def test_agentic_query_wrapper_never_embeds_jwt_in_source(self):
        from dev42_agentic_mcp_fix_e2e import render_query_wrapper
        secret_token = "eyJhbGciOiJIUzI1NiJ9.supersecret.signaturepart"
        js = render_query_wrapper(
            "D:/repo/cursor-integration/project-memory-mcp-client.js",
            "http://127.0.0.1:12345",
            "D:/state/agent_jwt.txt",
        )
        self.assertNotIn(secret_token, js)
        self.assertNotIn("Bearer ", js)
        self.assertIn("readFileSync", js)
        self.assertIn("ProjectMemoryMCPClient", js)
        self.assertIn("http://127.0.0.1:12345", js)


if __name__ == "__main__":
    unittest.main()
