#!/usr/bin/env python3
"""Static contract tests for web/project_handoff.html (D14 single-page three acts)."""

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PAGE = REPO_ROOT / "web/project_handoff.html"
LEGACY_PAGE = REPO_ROOT / "web/handoff.html"


class ProjectHandoffPageContractTests(unittest.TestCase):
    def setUp(self):
        self.html = PAGE.read_text(encoding="utf-8")

    def test_top_tabs_exact_three_labels_in_order(self):
        tabs = re.findall(r'<button class="act-tab[^"]*"[^>]*>([^<]+)</button>', self.html)
        self.assertEqual(tabs, ["保护密钥", "交接经验", "验证权限"])
        self.assertEqual(len(re.findall(r'<button class="act-tab[^"]*"', self.html)), 3)
        # Exactly one primary action button per act section.
        self.assertEqual(len(re.findall(r'class="primary-btn"', self.html)), 3)

    def test_uses_real_backend_and_mcp_and_role_login_endpoints(self):
        for needle in (
            "/api/role/login",
            "/api/v1/gateway/mask",
            "/api/v1/mcp/project-memory",
            "/api/v1/mcp/project-memory/stats",
            "query_project_experience",
            "/api/v1/project-memory/members/",
            "remove",
        ):
            self.assertIn(needle, self.html)

    def test_no_token_persistence_to_browser_storage_or_cookie(self):
        for forbidden in ("localStorage.setItem", "sessionStorage.setItem", "document.cookie", "window.localStorage"):
            self.assertNotIn(forbidden, self.html)
        # Outage handler must clear prior pass states and surface unavailable.
        self.assertIn("clearResultsForOutage", self.html)
        self.assertIn("setInterval(probeBackend", self.html)
        self.assertIn("AbortController", self.html)

    def test_legacy_fallback_pages_untouched_and_linked(self):
        self.assertTrue(LEGACY_PAGE.exists())
        legacy = LEGACY_PAGE.read_text(encoding="utf-8")
        self.assertIn("/api/v1/gateway/mask", legacy)
        self.assertIn('href="/web/handoff.html"', self.html)


if __name__ == "__main__":
    unittest.main()
