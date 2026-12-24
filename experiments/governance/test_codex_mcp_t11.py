#!/usr/bin/env python3
"""Unit tests for Codex JSONL parsing, argv config safety and redaction helpers."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from codex_mcp_t11_e2e import MCP_SERVER_NAME, TOKEN_ENV_VAR, codex_argv, parse_codex_jsonl, redact_text  # noqa: E402


class CodexT11HelperTests(unittest.TestCase):
    def test_argv_never_contains_jwt_and_uses_env_var(self):
        argv, prompt = codex_argv(r"C:\tools\codex.exe", Path(r"C:\tmp\clean"), "http://127.0.0.1:19999")
        joined = " ".join(argv)
        self.assertNotIn("eyJ", joined)
        self.assertIn(f'bearer_token_env_var="{TOKEN_ENV_VAR}"', joined)
        self.assertIn(f'url="http://127.0.0.1:19999/api/v1/mcp/project-memory"', joined)
        self.assertIn("workspace-write", argv)
        self.assertIn("--ephemeral", argv)
        # Prompt must not leak old or new route paths (agent must learn them via MCP).
        self.assertNotIn("/api/v1/auth/token", prompt)
        self.assertNotIn("/api/v1/auth/login", prompt)

    def test_parse_codex_jsonl_counts_mcp_calls_and_redacts_secrets(self):
        secret = "sk_test_topsecret_123456"
        lines = [
            '{"type":"thread.started","thread_id":"t1"}',
            '{"type":"item.completed","item":{"type":"mcp_tool_call","server":"yian_project_memory","tool":"query_project_experience","status":"completed"}}',
            '{"type":"item.completed","item":{"type":"command_execution","command":"python test_login_route.py","exit_code":0}}',
            '{"type":"item.completed","item":{"type":"agent_message","text":"done Bearer ' + secret + '"}}',
            '{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":4}}',
            'not json',
        ]
        parsed = parse_codex_jsonl("\n".join(lines), [secret])
        self.assertEqual(parsed["mcp_query_completed_count"], 1)
        self.assertFalse(parsed["raw_output_leak_free"], "fixture contains secret, leak detector must flag False")
        clean_parsed = parse_codex_jsonl('{"type":"turn.completed","usage":{"output_tokens":1}}', [secret])
        self.assertTrue(clean_parsed["raw_output_leak_free"])
        self.assertFalse(any(secret in m for m in parsed["agent_messages"]))
        self.assertEqual(parsed["usage"]["output_tokens"], 4)
        self.assertEqual(parsed["parse_errors"], 0)

    def test_redact_text_strips_bearer_and_given_tokens(self):
        out = redact_text("Authorization: Bearer abc.def.ghi and eyJxyz", ["eyJxyz"])
        self.assertNotIn("abc.def.ghi", out)
        self.assertNotIn("eyJxyz", out)
        self.assertEqual(MCP_SERVER_NAME, "yian_project_memory")


if __name__ == "__main__":
    unittest.main()
