from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]


class GovernanceFrontendContract(unittest.TestCase):
    def test_real_routes_and_ephemeral_credentials(self):
        script = (ROOT / "web/js/memory-governance.js").read_text(encoding="utf-8")
        page = (ROOT / "web/memory_governance.html").read_text(encoding="utf-8")
        for route in ("/api/v1/memory/ingest", "/api/v1/memory/retrieve", "/api/v1/memory/quarantine", "/api/v1/memory/output-redact", "/api/sessions/"):
            self.assertIn(route, script)
        for forbidden in ("localStorage", "sessionStorage", "innerHTML", "indexedDB"):
            self.assertNotIn(forbidden, script)
        self.assertLess(script.index("if (fixture) return"), script.index("await fetch("))
        self.assertIn("redirect: 'error'", script)
        self.assertIn('type="password"', page)
        self.assertIn('aria-live="polite"', page)
