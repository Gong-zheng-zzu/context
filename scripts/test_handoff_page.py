#!/usr/bin/env python3
"""Static contract checks for web/handoff.html (real behavior verified by handoff_d1_d3_e2e.py and browser QA)."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class HandoffPageContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "handoff.html").read_text(encoding="utf-8")

    def test_zero_external_cdn_and_required_real_endpoints(self) -> None:
        self.assertNotIn("cdn.jsdelivr.net", self.html)
        self.assertNotIn("https://cdn.", self.html)
        for endpoint in (
            "/api/role/login",
            "/api/v1/gateway/mask",
            "/api/v1/gateway/chat/completions",
            "/api/v1/gateway/status",
            "/api/v1/tools/intents",
            "/receiver/report",
        ):
            self.assertIn(endpoint, self.html)

    def test_no_browser_storage_of_tokens_or_jwt_and_model_labelled(self) -> None:
        self.assertNotIn("localStorage.setItem", self.html)
        self.assertNotIn("sessionStorage.setItem", self.html)
        self.assertIn("本地测试接收端", self.html)
        self.assertIn("非大模型", self.html)
        self.assertIn("DEV-42-ticket.txt", self.html)

    def test_never_renders_exec_token_variable_into_innerhtml(self) -> None:
        self.assertIn("state.execToken", self.html)
        # Direct interpolation of the raw token fields into HTML would leak them to the DOM.
        self.assertNotIn("${state.execToken}", self.html)
        self.assertNotIn("${token}", self.html)

    def test_existing_pages_preserved(self) -> None:
        self.assertTrue((ROOT / "web" / "governance_showcase.html").is_file())


if __name__ == "__main__":
    unittest.main()
