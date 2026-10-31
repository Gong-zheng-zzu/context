"""Read-only evidence verification regression tests using synthetic snapshots."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deletion_proof_verify as verifier


def signed_document() -> dict:
    stores = [*verifier.STORES, "bm25_index"]
    scope = {
        "target_user_id": "synthetic_target",
        "target_session_id": "synthetic_session",
        "control_session_id": "synthetic_control",
        "collection": "synthetic_collection",
    }
    scope_sha = verifier.canonical_digest(scope)
    document = {"scope": scope, "scope_sha256": scope_sha, "expected_trials": 2, "trials": []}
    for number in (1, 2):
        trial = {
            "trial": number,
            "scope_sha256": scope_sha,
            "verification": {"required_stores": stores, "target_post_count": dict.fromkeys(stores, 0)},
            "target_pre_count": dict.fromkeys(stores, 3),
            "target_post_count": dict.fromkeys(stores, 0),
            "control_pre_count": dict.fromkeys(stores, 3),
            "control_post_count": dict.fromkeys(stores, 3),
            "retrieval_probe": {"returned_doc_ids": [], "forbidden_doc_ids": []},
        }
        signature, key_id, key_source = verifier.sign_snapshot(verifier.binding_snapshot(trial))
        trial.update(signature=signature, verification_id=signature[:32], key_id=key_id,
                     key_source=key_source, signature_alg="HMAC-SHA256")
        document["trials"].append(trial)
    signature, key_id, key_source = verifier.sign_snapshot({
        "scope_sha256": scope_sha,
        "trials": [verifier.binding_snapshot(trial) for trial in document["trials"]],
    })
    document.update(signature=signature, key_id=key_id, key_source=key_source,
                    signature_alg="HMAC-SHA256")
    return document


class StrictDeletionEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {"EVIDENCE_HMAC_KEY": ""})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.document = signed_document()

    def test_valid_legacy_signature_protocol_still_passes(self):
        self.assertTrue(verifier.evaluate(self.document, "P4 本方案+绑定")["passed"])

    def test_every_trial_binding_is_verified(self):
        for field in ("verification_id", "signature", "key_id", "key_source", "signature_alg"):
            with self.subTest(field=field):
                document = signed_document()
                document["trials"][1][field] = "tampered"
                result = verifier.evaluate(document, "P4 本方案+绑定")
                self.assertFalse(result["passed"], field)
                self.assertEqual(result["failed_check"], "V6")

    def test_document_key_metadata_is_verified(self):
        for field in ("key_id", "key_source", "signature_alg"):
            with self.subTest(field=field):
                document = signed_document()
                document[field] = "tampered"
                self.assertFalse(verifier.evaluate(document, "P4 本方案+绑定")["passed"])

    def test_non_ascii_signature_is_rejected_without_crashing(self):
        self.document["trials"][0]["signature"] = "非法签名"
        self.assertFalse(verifier.evaluate(self.document, "P4 本方案+绑定")["passed"])

    def test_missing_control_store_is_rejected_in_every_round(self):
        for index in (0, 1):
            with self.subTest(index=index):
                document = signed_document()
                for field in ("control_pre_count", "control_post_count"):
                    document["trials"][index][field].pop("bm25_index")
                self.assertFalse(verifier.evaluate(document, "P3 本方案")["passed"])

    def test_zero_control_counts_do_not_prove_preservation(self):
        trial = self.document["trials"][0]
        trial["control_pre_count"]["qdrant"] = 0
        trial["control_post_count"]["qdrant"] = 0
        self.assertFalse(verifier.evaluate(self.document, "P3 本方案")["passed"])

    def test_malformed_counts_fail_closed(self):
        for field in ("target_pre_count", "target_post_count", "control_pre_count", "control_post_count"):
            for value in (True, "0", None):
                with self.subTest(field=field, value=value):
                    document = signed_document()
                    document["trials"][0][field]["qdrant"] = value
                    self.assertFalse(verifier.evaluate(document, "P3 本方案")["passed"])

    def test_missing_or_malformed_probe_fields_are_rejected(self):
        for probe in ({}, {"returned_doc_ids": []}, {"forbidden_doc_ids": []},
                      {"returned_doc_ids": None, "forbidden_doc_ids": []},
                      {"returned_doc_ids": "", "forbidden_doc_ids": []}):
            with self.subTest(probe=probe):
                self.document["trials"][0]["retrieval_probe"] = probe
                self.assertFalse(verifier.evaluate(self.document, "P3 本方案")["passed"])

    def run_report(self, document):
        with tempfile.TemporaryDirectory(prefix="deletion-evidence-test-") as temp:
            source = Path(temp) / "input.json"
            source.write_text(json.dumps(document), encoding="utf-8")
            out_dir = Path(temp) / "audit"
            with patch.object(sys, "argv", ["verify", "--result", str(source), "--out-dir", str(out_dir)]):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(verifier.main(), 0)
            return (json.loads((out_dir / "deletion_proof_eval.json").read_text(encoding="utf-8")),
                    (out_dir / "deletion_proof_eval.md").read_text(encoding="utf-8"))

    def test_unsigned_report_renders_p4_not_applicable(self):
        for trial in self.document["trials"]:
            trial.pop("signature")
        self.document.pop("signature")
        result, markdown = self.run_report(self.document)
        p4 = result["policies"]["P4 本方案+绑定"]
        self.assertFalse(p4["applicable"])
        self.assertIsNone(p4["detection_rate"])
        self.assertIn("不适用", markdown)

    def test_invalid_baseline_signature_cannot_yield_perfect_detection(self):
        self.document["trials"][1]["verification_id"] = "tampered"
        result, _ = self.run_report(self.document)
        self.assertFalse(result["binding"]["supported"])
        self.assertIsNone(result["policies"]["P4 本方案+绑定"]["detection_rate"])

    def test_demo_key_is_explicitly_not_strong_evidence(self):
        result, markdown = self.run_report(self.document)
        self.assertEqual(result["binding"]["evidence_level"], "demo_integrity")
        self.assertFalse(result["binding"]["strong_proof_eligible"])
        self.assertIn("演示", markdown)

    def test_configured_key_is_integrity_evidence_not_independent_deletion(self):
        with patch.dict(os.environ, {"EVIDENCE_HMAC_KEY": "synthetic-unit-test-secret"}):
            result, _ = self.run_report(signed_document())
        self.assertEqual(result["binding"]["evidence_level"], "authenticated_integrity")
        self.assertFalse(result["binding"]["independent_deletion_verified"])
        self.assertNotIn("synthetic-unit-test-secret", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
