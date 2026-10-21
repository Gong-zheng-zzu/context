#!/usr/bin/env python3
"""Static browser contract checks for the public memory-security surfaces."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
PUBLIC_PAGES = (
    "index.html",
    "competition_console.html",
    "competition-audit.html",
    "deletion_proof.html",
    "tech_dashboard.html",
    "multimodal_demo.html",
    "causal_reasoning_viz.html",
    "三维协同记忆图.html",
    "黑匣子.html",
    "数据调度.html",
    "隐私保护.html",
)


class MemorySecurityFrontendTests(unittest.TestCase):
    def read(self, name):
        return (WEB / name).read_text(encoding="utf-8")

    def test_all_public_pages_load_shared_shell(self):
        for name in PUBLIC_PAGES:
            source = self.read(name)
            self.assertIn('css/memory-security-theme.css', source, name)
            self.assertIn('js/memory-security-shell.js', source, name)

    def test_shared_shell_has_safe_navigation_and_mode_boundary(self):
        source = (WEB / "js" / "memory-security-shell.js").read_text(encoding="utf-8")
        for href in (
            "index.html",
            "competition_console.html",
            "tech_dashboard.html",
            "causal_reasoning_viz.html",
            "multimodal_demo.html",
            "三维协同记忆图.html",
            "deletion_proof.html",
            "competition-audit.html",
        ):
            self.assertIn(href, source)
        self.assertIn("OFFLINE FIXTURE", source)
        self.assertIn("LIVE", source)

    def test_destructive_and_sensitive_pages_do_not_fabricate_results(self):
        deletion = self.read("deletion_proof.html")
        self.assertIn("/api/sessions/${encodeURIComponent(SESSION_ID)}?dry_run=${dryRun}", deletion)
        self.assertIn("离线夹具禁止执行删除", deletion)
        self.assertNotIn("generateRandomHash", deletion)
        self.assertNotIn("setTimeout(() =>", deletion)
        self.assertNotIn("beforeCounts = [23, 17, 45, 1]", deletion)

        dashboard = self.read("tech_dashboard.html")
        self.assertNotIn("fallbackData", dashboard)
        self.assertNotIn("trojan_hippo: 23", dashboard)
        self.assertNotIn("rrf_fusion: 94.7", dashboard)

        multimodal = self.read("multimodal_demo.html")
        self.assertIn("请先在比赛主链控制台登录", multimodal)
        self.assertIn("未执行客户端模拟", multimodal)
        self.assertNotIn("降级到客户端模拟处理", multimodal)

    def test_public_materials_do_not_use_unsupported_claims(self):
        for name in PUBLIC_PAGES:
            source = self.read(name)
            self.assertNotRegex(source, r"司法级|不可伪造|物理级机器遗忘|100%拦截|99\.4%|94\.7%")

    def test_internal_links_point_to_existing_pages(self):
        existing = {path.name for path in WEB.glob("*.html")}
        for name in PUBLIC_PAGES:
            source = self.read(name)
            for target in re.findall(r"(?:href|location\.href)=[\"']([^\"'#?]+\.html)", source):
                self.assertIn(target, existing, f"{name} -> {target}")


if __name__ == "__main__":
    unittest.main()
