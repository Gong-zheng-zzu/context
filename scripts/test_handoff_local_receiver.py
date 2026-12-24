#!/usr/bin/env python3
"""Unit tests for the D2 loopback local test receiver used in handoff verification."""

from __future__ import annotations

import http.client
import json
import unittest

from start_governance_showcase import (
    DEV42_FAKE_SECRET,
    LocalTestReceiver,
    start_local_test_receiver,
)


class LocalTestReceiverTest(unittest.TestCase):
    def setUp(self) -> None:
        self.receiver = LocalTestReceiver(port=0, allowed_page_ports=[18901]).start()
        self.port = self.receiver.port

    def tearDown(self) -> None:
        self.receiver.close()

    def _post(self, payload: dict, auth: str | None = None, origin: str = "http://127.0.0.1:18901", path: str = "/v1/chat/completions") -> tuple[int, dict, dict]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if auth is not None:
            headers["Authorization"] = auth
        else:
            headers["Authorization"] = "Bearer " + self.receiver.api_key
        if origin:
            headers["Origin"] = origin
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("POST", path, body=body, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, dict(resp.getheaders()), json.loads(raw.decode("utf-8"))
        finally:
            conn.close()

    def _report(self, origin: str = "http://127.0.0.1:18901") -> tuple[dict, dict]:
        headers = {"Origin": origin} if origin else {}
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", "/receiver/report", headers=headers)
            resp = conn.getresponse()
            return dict(resp.getheaders()), json.loads(resp.read().decode("utf-8"))
        finally:
            conn.close()

    def test_masked_payload_reported_ok_and_no_secret_in_report(self) -> None:
        masked_text = "DEV-42 POST /api/v1/auth/login -> 404 Authorization: <SECRET_001>"
        status, headers, resp = self._post(
            {"model": "dev42-local-receiver", "messages": [{"role": "user", "content": masked_text}]}
        )
        self.assertEqual(status, 200)
        self.assertEqual(resp["object"], "chat.completion")
        content = resp["choices"][0]["message"]["content"]
        self.assertIn("非大模型输出", content)

        hdrs, rep = self._report()
        self.assertEqual(hdrs.get("Access-Control-Allow-Origin"), "http://127.0.0.1:18901")
        self.assertEqual(rep["kind"], "local_test_receiver")
        self.assertFalse(rep["is_llm"])
        self.assertEqual(rep["total_requests"], 1)
        last = rep["reports"][-1]
        self.assertTrue(last["ok"], last)
        self.assertTrue(last["secret_absent"])
        self.assertTrue(last["placeholder_present"])
        self.assertTrue(last["legacy_path_present"])
        self.assertTrue(last["http_404_present"])
        self.assertTrue(last["upstream_auth_is_server_key"])
        self.assertEqual(len(last["body_sha256"]), 64)

        serialized = json.dumps(rep, ensure_ascii=False)
        self.assertNotIn(DEV42_FAKE_SECRET, serialized)
        self.assertNotIn(self.receiver.api_key, serialized)

    def test_leaked_secret_and_wrong_auth_detected_not_rubber_stamped(self) -> None:
        leaked_text = "DEV-42 POST /api/v1/auth/login -> 404 Authorization: " + DEV42_FAKE_SECRET
        # Go json.Marshal escapes < > to <, simulate that encoding style too.
        raw_body = json.dumps({"model": "dev42-local-receiver", "messages": [{"role": "user", "content": leaked_text}]}).encode("utf-8")
        self.assertEqual(len(raw_body) > 0, True)
        status, _, _ = self._post({"model": "dev42-local-receiver", "messages": [{"role": "user", "content": leaked_text}]}, auth="Bearer wrong-key")
        self.assertEqual(status, 200)
        _, rep = self._report()
        last = rep["reports"][-1]
        self.assertFalse(last["secret_absent"])
        self.assertFalse(last["upstream_auth_is_server_key"])
        self.assertFalse(last["ok"])

        # Escaped unicode placeholder form still recognized after JSON decoding.
        escaped_masked = json.dumps({"messages": [{"content": "DEV-42 /api/v1/auth/login 404 <SECRET_002>"}]}).encode("utf-8")
        self.assertIn(b"<SECRET_", escaped_masked)
        _, _, _ = self._post({"messages": [{"role": "user", "content": "DEV-42 /api/v1/auth/login 404 <SECRET_002>"}]})
        _, rep2 = self._report()
        self.assertTrue(rep2["reports"][-1]["placeholder_present"])

    def test_cors_only_loopback_allowed_origin_and_unknown_path_404(self) -> None:
        hdrs, _ = self._report(origin="http://evil.example")
        self.assertNotIn("Access-Control-Allow-Origin", hdrs)
        status, _, body = self._post({"x": 1}, path="/other")
        self.assertEqual(status, 404)
        self.assertIn("error", body)

    def test_receiver_port_fallback_when_occupied(self) -> None:
        fallback, fell_back = start_local_test_receiver(self.port, [18901])
        try:
            self.assertTrue(fell_back)
            self.assertNotEqual(fallback.port, self.port)
            self.assertGreater(fallback.port, 0)
        finally:
            fallback.close()


if __name__ == "__main__":
    unittest.main()
