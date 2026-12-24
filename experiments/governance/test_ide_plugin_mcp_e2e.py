#!/usr/bin/env python3
"""Unit tests for ide_plugin_mcp_e2e pure helpers (no server / Ollama required)."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ide_plugin_mcp_e2e as mod  # noqa: E402


class IdePluginMcpE2eUnitTests(unittest.TestCase):
    def test_sanitize_for_report_redacts_nested_jwts(self):
        jwt = "eyJhbGciOiJIUzI1NiJ9.payload.signature"
        data = {"ok": "clean", "nested": {"err": f"token {jwt} rejected"}, "list": [jwt]}
        out = mod.sanitize_for_report(data, [jwt])
        self.assertEqual(out["ok"], "clean")
        self.assertNotIn(jwt, json.dumps(out, ensure_ascii=False))
        self.assertIn("<REDACTED_JWT>", out["nested"]["err"])
        self.assertEqual(out["list"], ["<REDACTED_JWT>"])

    def test_driver_and_compiled_client_paths_exist_after_compile(self):
        self.assertTrue(mod.DRIVER_JS.is_file(), f"missing driver {mod.DRIVER_JS}")
        src_ts = mod.EXT_DIR / "src/projectMemoryMcp.ts"
        self.assertTrue(src_ts.is_file())
        # Confirm the script builds isolated binaries and never touches bin/yian-server.exe or release_gate.
        text = Path(mod.__file__).read_text(encoding="utf-8")
        self.assertNotIn('"-o", "bin/', text)
        self.assertNotIn("release_gate", text)
        self.assertIn("yian_ide_mcp_build_", text)
        helper_text = (Path(mod.__file__).resolve().parent / "project_memory_d10_e2e.py").read_text(encoding="utf-8")
        self.assertIn('"OLLAMA_HOST": "http://127.0.0.1:9"', helper_text)
        self.assertIn('"LLM_DRIVEN_ENABLED": "false"', helper_text)


if __name__ == "__main__":
    unittest.main()
