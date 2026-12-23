import unittest
from causal_acceptance_eval import make_cases, valid_span, LABELS, summarize
from causal_frozen_benchmark import score


class CausalAcceptanceTests(unittest.TestCase):
    def test_frozen_cases_have_exact_source_spans_and_balanced_negatives(self):
        cases = make_cases()
        self.assertEqual(cases, make_cases())
        self.assertEqual(48, len({c["event_id"] for c in cases}))
        for category in ("positive", "no_causal", "negated", "temporal_inversion"):
            self.assertEqual(12, sum(c["category"] == category for c in cases))
        for case in cases:
            self.assertEqual("synthetic_unreviewed", case["annotation_status"])
            for rel in case["relations"]:
                for field in LABELS:
                    self.assertTrue(valid_span(case["text"], rel["spans"][field], rel[field]))

    def test_error_does_not_count_as_correct_abstention(self):
        case = next(c for c in make_cases() if c["category"] == "negated")
        row = dict(score(case, 503, {}), category="negated", latency_ms=1)
        result = summarize([row])
        self.assertIsNone(result["category_results"]["negated"]["correct_abstention_rate"])
        self.assertIsNone(result["strict_tuple_f1"])


if __name__ == "__main__": unittest.main()
