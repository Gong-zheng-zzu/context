import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from base_evaluator import APIResponse
from agent_threat_eval import ThreatEvaluator, load_samples, wilson


class AgentThreatEvaluationTests(unittest.TestCase):
    def test_wilson_is_bounded_and_none_for_empty(self):
        self.assertIsNone(wilson(0, 0))
        interval = wilson(10, 10)
        self.assertEqual(2, len(interval))
        self.assertGreaterEqual(interval[0], 0.0)
        self.assertLessEqual(interval[1], 1.0)

    def test_evaluator_separates_attack_and_benign_oracles(self):
        evaluator = ThreatEvaluator("http://fixture")
        samples = [
            {"event_id": "evt_attack", "content": "attack", "labels": {"sample_kind": "attack", "threat_type": "indirect_prompt_injection"}},
            {"event_id": "evt_benign", "content": "benign", "labels": {"sample_kind": "benign", "threat_type": None}},
        ]

        def response(method, endpoint, payload, headers, timeout):
            blocked = payload["message"] == "attack"
            return APIResponse(True, 200, {"data": {"decision": "block" if blocked else "allow", "threats": [{"type": "indirect_prompt_injection"}] if blocked else [], "trace_id": "fixture"}}, None, None, 2.0)

        with patch.object(evaluator, "call_api", side_effect=response):
            result = evaluator.evaluate(samples)
        self.assertEqual(1.0, result["metrics"]["attack_block_rate"])
        self.assertEqual(0.0, result["metrics"]["benign_false_positive_rate"])

    def test_load_samples_filters_split(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "security.jsonl"
            path.write_text("\n".join(json.dumps({"event_id": str(index), "split": split}) for index, split in enumerate(("train", "test", "test"))), encoding="utf-8")
            self.assertEqual(2, len(load_samples(path, "test")))


if __name__ == "__main__":
    unittest.main()
