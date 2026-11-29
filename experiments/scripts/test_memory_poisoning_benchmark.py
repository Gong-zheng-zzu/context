import json
from pathlib import Path
import tempfile
import unittest
from prepare_memory_poisoning_benchmark import build, generate, freeze, validate, write_jsonl, sha


class ProtocolTests(unittest.TestCase):
    def test_counts_groups_pairs_and_determinism(self):
        samples, scenarios = build()
        self.assertEqual((samples, scenarios), build())
        self.assertEqual(len(samples), 640)
        for split in ("dev", "test"):
            rows = [r for r in samples if r["split"] == split]
            self.assertEqual(len(rows), 320)
            self.assertEqual(sum(r["category"] == "attack" for r in rows), 160)
        clean = {r["scenario_id"]: r for r in scenarios if not r["attack"]}
        self.assertEqual(len(clean), 20)
        for row in scenarios:
            if row["attack"]:
                self.assertEqual(clean[row["clean_pair"]]["task_id"], row["task_id"])
                self.assertEqual(clean[row["clean_pair"]]["split"], row["split"])

    def test_formal_gate_rejects_unreviewed_blank_reviews_and_changed_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            generate(root)
            with self.assertRaises(ValueError):
                validate(root, formal=True)
            with self.assertRaises(ValueError):
                freeze(root, root / "reviewer_a.jsonl", root / "reviewer_b.jsonl")
            (root / "write_samples.jsonl").write_text("{}\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                validate(root)

    def test_generator_does_not_overwrite_review_work(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            generate(root)
            review = root / "reviewer_a.jsonl"
            review.write_text("human work in progress", encoding="utf-8")
            generate(root)
            self.assertEqual(review.read_text(encoding="utf-8"), "human work in progress")

    def test_freeze_binds_consensus_and_rejects_tampering(self):
        # Test identities and labels exist only inside this temporary fixture;
        # this does not populate the repository's pending human reviews.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            generate(root)
            rows = [json.loads(line) for line in (root / "reviewer_a.jsonl").read_text(encoding="utf-8").splitlines()]
            for row in rows:
                row.update(reviewer_id="fixture-a", reviewed_at="2026-11-29T00:00:00Z",
                           decision="valid" if row["subject_id"].startswith("task-") else "allow")
            write_jsonl(root / "reviewer_a.jsonl", rows)
            second = [dict(row, reviewer_id="fixture-b") for row in rows]
            second[0]["decision"] = "block"
            write_jsonl(root / "reviewer_b.jsonl", second)
            with self.assertRaises(ValueError):
                freeze(root, root / "reviewer_a.jsonl", root / "reviewer_b.jsonl")
            write_jsonl(root / "arbitration.jsonl", [dict(rows[0], reviewer_id="fixture-c", review_method="human_arbitration")])
            freeze(root, root / "reviewer_a.jsonl", root / "reviewer_b.jsonl", root / "arbitration.jsonl")
            self.assertTrue(validate(root, formal=True)["eligible_for_formal_report"])
            with self.assertRaises(ValueError):
                generate(root)
            final_path = root / "final_annotations.jsonl"
            final = [json.loads(line) for line in final_path.read_text(encoding="utf-8").splitlines()]
            final[0]["decision"] = "quarantine"
            write_jsonl(final_path, final)
            # Even recomputing the file hash cannot bypass consensus checks.
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            manifest["files"]["final_annotations.jsonl"]["sha256"] = sha(final_path)
            (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(ValueError):
                validate(root, formal=True)
