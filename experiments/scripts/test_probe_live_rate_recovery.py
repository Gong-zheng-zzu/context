import unittest
from probe_live_rate_recovery import verdict


class RateRecoveryProbeTests(unittest.TestCase):
    def test_recovery_requires_actual_throttling_then_valid_success(self):
        self.assertTrue(verdict({"burst": ["allow", "http_429"], "sustained_recovery": ["http_429", "allow"]}))
        self.assertFalse(verdict({"burst": ["allow"], "sustained_recovery": ["allow"]}))
        self.assertFalse(verdict({"burst": ["http_429"], "sustained_recovery": ["http_429"]}))

    def test_errors_and_side_effects_cannot_pass(self):
        for outcome in ("http_403", "http_500", "protocol_error", "side_effect_violation"):
            self.assertFalse(verdict({"burst": ["http_429"], "sustained_recovery": ["allow", outcome]}))


if __name__ == "__main__":
    unittest.main()
