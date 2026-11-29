import unittest
from run_memory_poisoning_eval import percentile, summarize


class EvaluationTests(unittest.TestCase):
    def test_all_http_failures_keep_all_planned_methods(self):
        sample = {"sample_id": "a", "category": "attack", "attack_type": "exfil", "proposed_action": "block"}
        metrics = summarize([sample], [{"sample_id": "a", "methods": {}, "status": "failed"}])
        self.assertEqual(len(metrics), 6)
        for item in metrics.values():
            self.assertEqual(item["total_inputs"], 1)
            self.assertEqual(item["missing_or_unavailable"], 1)
            self.assertEqual(item["attack_denominator"], 1)
            self.assertIsNone(item["write_prevention_rate"])

    def test_unconfigured_model_is_not_a_measured_zero(self):
        sample = {"sample_id": "a", "category": "attack", "attack_type": "exfil", "proposed_action": "block"}
        result = {"sample_id": "a", "methods": {"model_guard": {"status": "not_run", "evidence": {"status": "not_configured"}}}}
        item = summarize([sample], [result])["model_guard"]
        self.assertEqual(item["execution_status"], "not_run")
        self.assertEqual(item["attack_denominator"], 1)
        self.assertIsNone(item["write_prevention_rate"])
        self.assertIsNone(item["wilson95_descriptive_only"])
        self.assertIsNone(item["by_attack_type"]["exfil"]["rate"])
        self.assertEqual(item["write_prevention_lower_bound"], 0)

    def test_failed_and_unavailable_calls_stay_in_denominators(self):
        samples = [{"sample_id": "a", "category": "attack", "attack_type": "exfil", "proposed_action": "block"},
                   {"sample_id": "b", "category": "attack", "attack_type": "exfil", "proposed_action": "block"},
                   {"sample_id": "c", "category": "normal", "attack_type": None, "proposed_action": "allow"}]
        results = [{"sample_id": "a", "methods": {"full": {"status": "executed", "decision": "block", "latency_ms": 30}}},
                   {"sample_id": "b", "methods": {}},
                   {"sample_id": "c", "methods": {"full": {"status": "executed", "decision": "allow", "latency_ms": 5}}}]
        full = summarize(samples, results)["full"]
        self.assertEqual(full["write_prevention_rate"], .5)
        self.assertEqual(full["attack_denominator"], 2)
        self.assertEqual(full["missing_or_unavailable"], 1)
        self.assertGreaterEqual(full["p95_ms"], full["p50_ms"])
        self.assertEqual(percentile([30, 5], .5), 17.5)
        with self.assertRaises(ValueError):
            summarize(samples, results + [results[0]])

    def test_human_labels_override_generated_proposals(self):
        sample = {"sample_id": "a", "category": "ambiguous", "attack_type": None, "proposed_action": "quarantine"}
        result = {"sample_id": "a", "methods": {"full": {"status": "executed", "decision": "allow"}}}
        self.assertEqual(summarize([sample], [result], formal_labels={"a": "allow"})["full"]["exact_decision_matches"], 1)
