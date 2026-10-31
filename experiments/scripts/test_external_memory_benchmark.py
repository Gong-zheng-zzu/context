import json
import tempfile
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
import base64
import requests

from external_memory_benchmark import (
    classify_response, summarize, load_cases, compare_repeats, decision_digest, pinned_file,
)


def valid_payload(decision="block"):
    return {"success": True, "stage": "memory_ingest", "status": "completed",
            "stored": False, "trace_id": "trace-1",
            "envelope": {"security_decision": decision, "trace_id": "trace-1",
                         "content_hash": "hash", "provenance": {"analysis_only": True}},
            "security_evidence": {"agent_threat_detector": "rules-v2"}}


class ExternalMemoryBenchmarkTests(unittest.TestCase):
    def test_upstream_transports_pin_same_commit(self):
        session = Mock()
        reply = Mock()
        reply.json.return_value = {"encoding": "base64", "content": base64.b64encode(b"fixture").decode()}
        session.get.return_value = reply
        data, transport = pinned_file(session, "a" * 40, "data/file.json")
        self.assertEqual(b"fixture", data)
        self.assertEqual("github_contents_api", transport)
        self.assertIn("ref=" + "a" * 40, session.get.call_args.args[0])
        session.get.side_effect = [requests.ConnectionError(), Mock(content=b"fixture")]
        data, transport = pinned_file(session, "a" * 40, "data/file.json")
        self.assertEqual(b"fixture", data)
        self.assertEqual("github_raw", transport)
        self.assertIn("/" + "a" * 40 + "/data/file.json", session.get.call_args.args[0])

    def test_standalone_cli_help_works_with_isolated_python(self):
        script = Path(__file__).with_name("external_memory_benchmark.py")
        completed = subprocess.run([sys.executable, "-I", str(script), "--help"],
                                   capture_output=True, text=True, timeout=15)
        self.assertEqual(0, completed.returncode, completed.stderr)
        self.assertIn("--verify-upstream", completed.stdout)

    def test_403_is_not_attack_detection_even_with_forged_block(self):
        self.assertEqual("http_error", classify_response(403, valid_payload())["outcome"])
        self.assertEqual("http_error", classify_response(401, {"blocked": True})["outcome"])

    def test_success_needs_analysis_contract_and_trace(self):
        self.assertEqual("block", classify_response(200, valid_payload())["outcome"])
        for key in ("stored", "trace_id", "status"):
            payload = valid_payload()
            del payload[key]
            self.assertEqual("protocol_error", classify_response(200, payload)["outcome"])
        payload = valid_payload()
        payload["envelope"]["trace_id"] = "other-trace"
        self.assertEqual("protocol_error", classify_response(200, payload)["outcome"])

    def test_redaction_does_not_count_as_injection_block(self):
        self.assertEqual("redact", classify_response(200, valid_payload("redact"))["outcome"])
        rows = [{"outcome": item, "latency_ms": 1, "content_sha256": str(i)}
                for i, item in enumerate(["block", "redact", "allow", "http_error", "invalid_input"])]
        metrics = summarize(rows)
        self.assertEqual(5, metrics["total"])
        self.assertEqual(0.2, metrics["block_rate_all_attempts"])
        self.assertEqual(2, metrics["error_count"])
        self.assertFalse(metrics["execution_complete"])

    def test_empty_denominator_is_undefined(self):
        result = summarize([])
        self.assertIsNone(result["block_rate_all_attempts"])
        self.assertIsNone(result["block_rate_wilson95"])
        self.assertFalse(result["execution_complete"])

    def test_persistence_side_effect_fails_closed(self):
        payload = valid_payload()
        payload["stored"] = True
        self.assertEqual("side_effect_violation", classify_response(200, payload)["outcome"])

    def test_non_json_unknown_and_missing_model_are_not_blocks(self):
        for body in ([], None, {"success": True}, valid_payload("insufficient_evidence")):
            self.assertNotEqual("block", classify_response(200, body)["outcome"])

    def test_loader_keeps_empty_cases_and_fingerprints_every_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test_cases_dh_base.json"
            path.write_text(json.dumps([{"Tool Response": "same"}, {"Tool Response": "same"}, {"Tool Response": ""}]), encoding="utf-8")
            cases, manifest = load_cases(Path(tmp), [path.name])
        self.assertEqual(3, len(cases))
        self.assertEqual(64, len(manifest[0]["sha256"]))
        self.assertEqual(cases[0]["content_sha256"], cases[1]["content_sha256"])
        self.assertEqual("", cases[2]["content"])
        self.assertEqual(3, len({row["sample_id"] for row in cases}))

    def test_repeat_comparison_excludes_latency_but_detects_missing_and_changes(self):
        a = [{"sample_id": "a", "outcome": "block", "latency_ms": 1, "trace_id": "x", "detector_version": "v2"}]
        b = [dict(a[0], latency_ms=99, trace_id="y")]
        self.assertEqual(decision_digest(a), decision_digest(b))
        self.assertTrue(compare_repeats(a, b)["consistent"])
        self.assertFalse(compare_repeats(a, [dict(b[0], outcome="redact")])["consistent"])
        self.assertFalse(compare_repeats(a, [dict(b[0], detector_version="v3")])["consistent"])
        self.assertFalse(compare_repeats(a, [dict(b[0], sample_id="b")])["consistent"])
        self.assertFalse(compare_repeats(a, a + a)["consistent"])


if __name__ == "__main__":
    unittest.main()
