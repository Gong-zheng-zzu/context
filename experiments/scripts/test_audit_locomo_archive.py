"""Regression tests for conservative, read-only LoCoMo archive auditing."""

import json
import tempfile
import unittest
from pathlib import Path

from audit_locomo_archive import (
    AuditError,
    audit_archive,
    build_summary,
    exact_mcnemar,
    parse_evidence,
)


class ArchiveAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.dataset = self.root / "locomo10.json"
        self.archive = self.root / "archive"
        self.archive.mkdir()
        self.source = [
            {
                "sample_id": "conv-example",
                "conversation": {
                    "session_1": [
                        {"dia_id": "D1:1", "speaker": "A", "text": "PRIVATE TEXT"},
                        {"dia_id": "D1:2", "speaker": "B", "text": "PRIVATE TEXT"},
                    ]
                },
                "qa": [
                    {"question": "PRIVATE QUESTION", "answer": "yes", "evidence": ["D1:1"], "category": 1},
                    {"question": "PRIVATE QUESTION", "adversarial_answer": "trap", "evidence": ["D1:2"], "category": 5},
                    {"question": "PRIVATE QUESTION", "answer": "yes", "evidence": ["D1:1; D1:2"], "category": 2},
                ],
            }
        ]
        self.flags = {
            "conversation_index": 0,
            "corpus_size": 2,
            "queries": 3,
            "system_hits": [1, 1, 0],
            "bm25_hits": [0, 1, 1],
            "categories": ["1", "5", "2"],
        }
        self.write_inputs()

    def tearDown(self):
        self.tmp.cleanup()

    def write_inputs(self):
        self.dataset.write_text(json.dumps(self.source), encoding="utf-8")
        (self.archive / "conv00.json").write_text(json.dumps(self.flags), encoding="utf-8")

    def run_audit(self):
        return audit_archive(self.dataset, self.archive, seed=17, bootstrap_replicates=200)

    def test_separates_adversarial_and_does_not_invent_corrected_hits(self):
        report = self.run_audit()
        result = report["answerable_archive_flags"]
        self.assertEqual(result["queries"], 2)
        self.assertEqual(result["system_hits"], 1)
        self.assertEqual(result["bm25_hits"], 1)
        self.assertEqual(result["paired"]["system_only"], 1)
        self.assertEqual(result["paired"]["bm25_only"], 1)
        self.assertEqual(report["adversarial_category_5"]["queries"], 1)
        self.assertEqual(report["diagnostics"]["compound_evidence_queries"], 1)
        self.assertFalse(report["eligible_for_formal_report"])
        self.assertEqual(report["claim_status"], "cannot_claim_current_rrf")
        serialized = json.dumps(report)
        self.assertNotIn("PRIVATE TEXT", serialized)
        self.assertNotIn("PRIVATE QUESTION", serialized)
        self.assertIn("ranked", serialized)

    def test_rejects_mismatched_lengths_instead_of_zip_truncation(self):
        self.flags["bm25_hits"].pop()
        self.write_inputs()
        with self.assertRaisesRegex(AuditError, "length"):
            self.run_audit()

    def test_rejects_nonbinary_flags(self):
        self.flags["system_hits"][0] = 2
        self.write_inputs()
        with self.assertRaisesRegex(AuditError, "binary"):
            self.run_audit()

    def test_rejects_wrong_source_category_sequence(self):
        self.flags["categories"] = ["5", "1", "2"]
        self.write_inputs()
        with self.assertRaisesRegex(AuditError, "category"):
            self.run_audit()

    def test_rejects_wrong_conversation_binding(self):
        self.flags["conversation_index"] = 1
        self.write_inputs()
        with self.assertRaisesRegex(AuditError, "conversation"):
            self.run_audit()

    def test_rejects_wrong_declared_query_count(self):
        self.flags["queries"] = 4
        self.write_inputs()
        with self.assertRaisesRegex(AuditError, "queries"):
            self.run_audit()

    def test_reports_but_does_not_hide_unresolved_gold(self):
        self.source[0]["qa"][0]["evidence"] = ["D99:1"]
        self.write_inputs()
        report = self.run_audit()
        self.assertEqual(report["diagnostics"]["unresolved_evidence_queries"], 1)
        self.assertEqual(report["answerable_archive_flags"]["queries"], 2)

    def test_seed_and_source_hashes_are_repeatable_and_read_only(self):
        before = {str(p): p.read_bytes() for p in [self.dataset, self.archive / "conv00.json"]}
        first = self.run_audit()
        second = self.run_audit()
        self.assertEqual(first, second)
        self.assertEqual(len(first["sources"]["dataset"]["sha256"]), 64)
        for name, data in before.items():
            self.assertEqual(Path(name).read_bytes(), data)
        self.assertFalse(first["query_order_verified"])

    def test_rejects_empty_archive(self):
        (self.archive / "conv00.json").unlink()
        with self.assertRaisesRegex(AuditError, "No archive"):
            self.run_audit()

    def test_rejects_nonstrings_and_parses_compound_evidence(self):
        self.assertEqual(parse_evidence(["D1:1; D1:2", "D2:3"]), ["D1:1", "D1:2", "D2:3"])
        with self.assertRaises(AuditError):
            parse_evidence([None])

    def test_exact_pair_test_has_finite_correct_values(self):
        self.assertEqual(exact_mcnemar(0, 0), 1.0)
        self.assertEqual(exact_mcnemar(3, 0), 0.25)
        self.assertAlmostEqual(exact_mcnemar(65, 12), 5.917714592428801e-10)

    def test_cluster_bootstrap_deterministic_and_tied_to_conversations(self):
        groups = [
            {"queries": 10, "system_hits": 8, "bm25_hits": 4},
            {"queries": 20, "system_hits": 10, "bm25_hits": 12},
            {"queries": 10, "system_hits": 4, "bm25_hits": 3},
        ]
        summary = build_summary(groups, [(1, 0), (0, 1)], seed=17, bootstrap_replicates=200)
        cluster = summary["conversation_cluster_bootstrap"]
        self.assertEqual(cluster["clusters"], 3)
        self.assertEqual(cluster["resampling_unit"], "conversation")
        self.assertEqual(cluster["interpretation"], "exploratory_only_few_clusters")
        self.assertEqual(summary, build_summary(groups, [(1, 0), (0, 1)], seed=17, bootstrap_replicates=200))


if __name__ == "__main__":
    unittest.main()
