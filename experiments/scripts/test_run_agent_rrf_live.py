"""Paired source ablation protocol checks; no network or business writes."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("run_agent_rrf_live", Path(__file__).with_name("run_agent_rrf_live.py"))
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class AgentRRFLiveTest(unittest.TestCase):
    def test_corpus_and_queries_are_deterministic_and_resolvable(self):
        a, q = runner.build_dataset("isolated")
        self.assertEqual((a, q), runner.build_dataset("isolated"))
        self.assertEqual(len(a), 500)
        self.assertEqual(len(q), 300)
        ids = {row["doc_id"] for row in a}
        for query in q:
            self.assertTrue(set(query["relevant_doc_ids"]) <= ids)

    def test_metrics_use_denominator_and_do_not_backfill_unknown_ids(self):
        result = runner.score_ranking(["foreign", "good", "good"], ["good"], 2)
        self.assertEqual(result["mrr"], 0.5)
        self.assertEqual(result["recall_at_5"], 1)
        self.assertEqual(result["precision_at_5"], 0.5)

    def test_protocol_rejects_missing_hashes_and_legacy_source_aliases(self):
        with self.assertRaises(ValueError):
            runner.validate_retrieval({"contexts": [], "retrieval_metadata": {"retrieval_source_contract": "legacy"}}, {})


if __name__ == "__main__":
    unittest.main()
