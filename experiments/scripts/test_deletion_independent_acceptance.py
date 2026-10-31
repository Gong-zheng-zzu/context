"""Contract tests for isolated, independently observed deletion acceptance."""

import importlib.util
import json
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("deletion_independent_acceptance.py")


class IndependentDeletionAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("deletion_independent_acceptance", SCRIPT)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def test_cleanup_scope_requires_unpredictable_reserved_prefix(self):
        for value in ("production", "eval_retrieval_test", "acceptdel_target_short", "acceptdel_target_../bad"):
            with self.subTest(value=value):
                self.assertRaises(ValueError, self.module.validate_session, value)
        self.assertEqual(self.module.validate_session("acceptdel_target_" + "a" * 32), "acceptdel_target_" + "a" * 32)

    def test_direct_count_requires_all_stores_and_real_control(self):
        target = {"qdrant": 0, "neo4j": 0, "timescaledb": 0}
        control = {"qdrant": 2, "neo4j": 2, "timescaledb": 2}
        self.assertTrue(self.module.verify_independent_counts(target, control, control))
        self.assertFalse(self.module.verify_independent_counts({"qdrant": 0}, control, control))
        self.assertFalse(self.module.verify_independent_counts(target, {}, {}))
        self.assertFalse(self.module.verify_independent_counts(target, control, {**control, "neo4j": 1}))

    def test_safe_response_omits_raw_content_auth_and_scope(self):
        response = {"result": {"session_id": "hidden", "user_id": "hidden", "trace_id": "t1",
                               "complete": True, "idempotent": True, "stores": [],
                               "content": "RAW", "token": "JWT", "signature": "SIGNATURE"}}
        sanitized = self.module.safe_response(response)
        serialized = json.dumps(sanitized)
        for hidden in ("hidden", "RAW", "JWT", "SIGNATURE"):
            self.assertNotIn(hidden, serialized)
        self.assertEqual(sanitized["trace_id"], "t1")

    def test_idempotent_requires_second_real_complete_zero_response(self):
        valid = {"complete": True, "idempotent": True, "stores": [
            {"store": store, "status": "deleted", "before": 0, "after": 0, "deleted": 0}
            for store in self.module.REQUIRED_API_STORES]}
        self.assertTrue(self.module.verify_idempotent_response(valid))
        self.assertFalse(self.module.verify_idempotent_response({**valid, "idempotent": False}))
        self.assertFalse(self.module.verify_idempotent_response({**valid, "stores": []}))

    def test_bm25_and_cache_positive_pre_and_control_preservation_required(self):
        pre = {"stores": [{"store": store, "before": 2} for store in self.module.REQUIRED_API_STORES]}
        deleted = {"complete": True, "stores": [{"store": store, "status": "deleted", "after": 0}
                                                 for store in self.module.REQUIRED_API_STORES]}
        self.assertTrue(self.module.verify_api_counts(pre, deleted, pre, pre))
        incomplete = {"stores": [item for item in pre["stores"] if item["store"] != "bm25_index"]}
        self.assertFalse(self.module.verify_api_counts(incomplete, deleted, pre, pre))


if __name__ == "__main__":
    unittest.main()
