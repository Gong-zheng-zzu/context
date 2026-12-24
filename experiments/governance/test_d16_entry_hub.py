#!/usr/bin/env python3
"""Static contract checks for D16 entry convergence and legacy URL compatibility."""

from __future__ import annotations

import re
from pathlib import Path
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
WEB = REPO_ROOT / "web"

CARE_PAGES = (
    "role_selection.html", "caregiver_chat.html", "doctor_chat.html",
    "family_chat.html", "elder_voice_chat.html",
)


def html_href_targets(source: str) -> list[str]:
    return re.findall(r'href="([^"#?]+\.html)(?:[^\"]*)"', source)


class D16EntryHubTests(unittest.TestCase):
    def setUp(self):
        self.index = (WEB / "index.html").read_text(encoding="utf-8")
        self.legacy = (WEB / "index_legacy.html").read_text(encoding="utf-8")
        self.workbench = (WEB / "project_memory_workbench.html").read_text(encoding="utf-8")
        self.directory = (WEB / "entry_directory.html").read_text(encoding="utf-8")

    def test_index_keeps_theme_contract_and_has_no_legacy_nav_or_cdn(self):
        self.assertIn("css/memory-security-theme.css", self.index)
        self.assertIn("js/memory-security-shell.js", self.index)
        self.assertIn('data-memory-security-shell="ready"', self.index)
        self.assertNotIn("unified-nav.js", self.index)
        self.assertNotIn("https://cdn.", self.index)
        self.assertNotIn("http://cdn.", self.index)
        # No fake random metrics from the old command-center page.
        self.assertNotIn("Math.random()", self.index)

    def test_index_default_entries_converge_to_three_work_tabs_and_three_act(self):
        for needle in (
            "project_memory_workbench.html?tab=memory",
            "project_memory_workbench.html?tab=review",
            "project_memory_workbench.html?tab=audit",
            'href="project_handoff.html"',
            'href="entry_directory.html"',
            'href="index_legacy.html"',
            'href="handoff.html"',
            'href="competition_console.html"',
        ):
            self.assertIn(needle, self.index)
        for care in CARE_PAGES:
            self.assertNotIn(care, self.index)

    def test_legacy_index_preserved_verbatim_for_fallback(self):
        import subprocess
        # Compare against the pre-D16 commit (HEAD~ of fe474fd), not HEAD:web/index.html
        # which became the new converged entry page after commit fe474fd.
        committed = subprocess.check_output(["git", "show", "fe474fd~1:web/index.html"], cwd=str(REPO_ROOT))
        self.assertEqual((WEB / "index_legacy.html").read_bytes(), committed)
        self.assertIn("<title>忆安智护 | AGENT 记忆安全指挥中心</title>", self.legacy)
        self.assertIn("tech_dashboard.html", self.legacy)
        self.assertIn('href="handoff.html"', self.index)

    def test_workbench_has_exact_three_work_tabs_and_real_endpoints(self):
        tabs = re.findall(r'<button class="tab-btn[^"]*"[^>]*data-tab="[^"]+"[^>]*>([^<]+)</button>', self.workbench)
        self.assertEqual(tabs, ["项目记忆", "待审批", "审计记录"])
        for endpoint in (
            "/api/role/login",
            "/api/v1/project-memory/search",
            "/api/v1/project-memory/proposals",
            "/api/v1/project-memory/events",
        ):
            self.assertIn(endpoint, self.workbench)
        for forbidden in ("localStorage.setItem", "sessionStorage.setItem", "localStorage.getItem", "document.cookie"):
            self.assertNotIn(forbidden, self.workbench)
        self.assertIn("function esc(", self.workbench)
        self.assertIn("window.__workbenchState", self.workbench)

    def test_elderly_pages_only_in_collapsed_archive_on_secondary_directory(self):
        self.assertIn('<details id="legacy-care-archive">', self.directory)
        # Split out the archive <details> block and assert care links appear nowhere outside it.
        pre, rest = self.directory.split('<details id="legacy-care-archive">', 1)
        self.assertNotIn("</details>", pre)
        for care in CARE_PAGES:
            self.assertNotIn(care, pre)
            self.assertIn(care, rest)

    def test_all_internal_html_links_exist_on_disk(self):
        existing = {p.name for p in WEB.glob("*.html")}
        for name, src in (("index.html", self.index), ("project_memory_workbench.html", self.workbench), ("entry_directory.html", self.directory)):
            targets = html_href_targets(src)
            self.assertTrue(targets, name)
            for t in targets:
                self.assertIn(t, existing, f"{name} -> {t}")


if __name__ == "__main__":
    unittest.main()
