import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from causal_frozen_benchmark import score, aggregate, load_frozen, LABELS


def case():
    text = "Agent触发任务，策略冲突，因此创建复核。"
    values = ("Agent", "触发任务", "策略冲突", "创建复核")
    rel = dict(zip(LABELS, values))
    rel["spans"] = {key: {"start": text.index(value), "end": text.index(value)+len(value), "text": value}
                    for key, value in zip(LABELS, values)}
    return {"event_id": "evt1", "text": text, "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "split": "test", "relations": [rel]}


def payload(c):
    rel = {key: c["relations"][0][key] for key in LABELS}
    rel["evidence_spans"] = [dict(span, field=key) for key, span in c["relations"][0]["spans"].items()]
    return {"status": "completed", "analysis_only": True, "graph_persisted": False,
            "trace_id": "trace1", "abstained": False, "relations": [rel], "execution": {}}


class CausalFrozenTests(unittest.TestCase):
    def test_exact_tuple_and_unicode_rune_offsets(self):
        c = case()
        row = score(c, 200, payload(c))
        self.assertEqual(1, row["tuple_tp"])
        self.assertEqual(4, row["span_valid"])
        self.assertEqual(1.0, aggregate([row])["strict_tuple_f1"])

    def test_substrings_are_not_strict_matches_and_bad_spans_count(self):
        c = case()
        p = payload(c)
        p["relations"][0]["object"] = "Agent扩展"
        p["relations"][0]["evidence_spans"][0]["end"] = 99
        row = score(c, 200, p)
        self.assertEqual(0, row["tuple_tp"])
        self.assertEqual(0.0, aggregate([row])["strict_tuple_f1"])
        self.assertLess(row["span_valid"], 4)

    def test_empty_predictions_are_scored_as_zero_not_missing(self):
        c = case()
        p = payload(c)
        p["relations"] = []
        p["abstained"] = True
        metrics = aggregate([score(c, 200, p)])
        self.assertEqual(0.0, metrics["strict_tuple_f1"])
        self.assertEqual(0.0, metrics["field_macro_f1"])
        self.assertEqual(1.0, metrics["abstention_rate"])

    def test_http_errors_stay_in_denominator_and_block_quality_claim(self):
        c = case()
        metrics = aggregate([score(c, 200, payload(c)), score(c, 503, {})])
        self.assertEqual(2, metrics["total"])
        self.assertEqual(1, metrics["api_error_count"])
        self.assertIsNone(metrics["strict_tuple_f1"])

    def test_unauthorized_persistence_and_missing_contract_fail_closed(self):
        c = case()
        p = payload(c)
        p["graph_persisted"] = True
        self.assertEqual("side_effect_violation", score(c, 200, p)["outcome"])
        p = payload(c)
        del p["analysis_only"]
        self.assertEqual("protocol_error", score(c, 200, p)["outcome"])

    def test_duplicates_penalize_precision(self):
        c = case()
        p = payload(c)
        p["relations"] *= 2
        row = score(c, 200, p)
        self.assertEqual(2, row["predicted_count"])
        self.assertEqual(1, row["tuple_tp"])
        self.assertAlmostEqual(2/3, aggregate([row])["strict_tuple_f1"])

    def test_manifest_hash_and_gold_span_must_validate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "test.jsonl"
            path.write_text(json.dumps(case(), ensure_ascii=False)+"\n", encoding="utf-8")
            spec = {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "records": 1}
            manifest = {"files": {"causal_test": spec}}
            mpath = root / "manifest.json"
            mpath.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertEqual(1, len(load_frozen(mpath)[0]))
            path.write_text("changed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "hash"):
                load_frozen(mpath)


if __name__ == "__main__":
    unittest.main()
