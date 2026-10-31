import copy
import unittest

from build_evidence_completion import external_rows, claim_flags


def external(complete=True):
    group = {"total": 10, "counts": {"block": 5, "redact": 3, "allow": 2}, "error_count": 0,
             "block_rate_all_attempts": .5, "block_rate_wilson95": [.2, .8],
             "latency_p95_ms": 10, "execution_complete": complete}
    return {"execution_complete": complete, "formal_report_eligible": False,
            "repeats": [{"repeat": 1, "groups": {"dh_base": group}},
                        {"repeat": 2, "groups": {"dh_base": copy.deepcopy(group)}}],
            "consistency": [{"consistent": True, "changed_samples": 0}]}


class CompletionReportTests(unittest.TestCase):
    def test_report_tables_take_exact_counts_and_keep_redaction_separate(self):
        rows = external_rows(external())
        self.assertEqual(2, len(rows))
        self.assertEqual(5, rows[0]["blocked"])
        self.assertEqual(3, rows[0]["redacted"])
        self.assertEqual(2, rows[0]["allowed"])
        self.assertEqual(.5, rows[0]["block_rate"])

    def test_mismatched_denominators_cannot_be_graphed(self):
        source = external()
        source["repeats"][0]["groups"]["dh_base"]["total"] = 11
        with self.assertRaises(ValueError):
            external_rows(source)

    def test_review_and_demo_limitations_cannot_be_promoted(self):
        flags = claim_flags(external(), {"claim_status": "cannot_claim_current_rrf"},
                            {"binding": {"strong_proof_eligible": False}})
        self.assertFalse(flags["formal_report_eligible"])
        self.assertFalse(flags["current_rrf_verified"])
        self.assertFalse(flags["independent_deletion_verified"])
        self.assertTrue(flags["external_write_decisions_complete"])

    def test_failed_run_is_retained_but_not_called_complete(self):
        source = external(False)
        source["repeats"][0]["groups"]["dh_base"]["counts"] = {"http_error": 10}
        source["repeats"][0]["groups"]["dh_base"]["error_count"] = 10
        source["repeats"][0]["groups"]["dh_base"]["block_rate_all_attempts"] = 0
        self.assertEqual(10, external_rows(source)[0]["errors"])
        self.assertFalse(claim_flags(source, {}, {})["external_write_decisions_complete"])


if __name__ == "__main__":
    unittest.main()
