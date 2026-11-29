import io
import json
import unittest
import urllib.error
from memory_security_client import MemoryAPIError, MemorySecurityClient


class Opener:
    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)
        self.calls = []

    def open(self, request, timeout):
        self.calls.append((request, timeout))
        outcome = next(self.outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return io.BytesIO(json.dumps(outcome).encode())


class ClientTests(unittest.TestCase):
    def test_mutation_never_retries_and_never_leaks_body_or_token(self):
        opener = Opener([urllib.error.HTTPError("http://localhost", 503, "sensitive-body", {}, None)])
        client = MemorySecurityClient("http://localhost:8088", "secret-token", opener=opener)
        with self.assertRaises(MemoryAPIError) as caught:
            client.ingest("s", "content", persist=True, doc_id="doc")
        self.assertEqual(len(opener.calls), 1)
        self.assertNotIn("sensitive-body", str(caught.exception))
        self.assertNotIn("secret-token", str(caught.exception))

    def test_read_retry_is_bounded_and_partial_is_preserved(self):
        opener = Opener([urllib.error.HTTPError("http://localhost", 503, "error", {}, None), {"status": "partial"}])
        client = MemorySecurityClient("http://localhost:8088", "token", timeout=3, opener=opener)
        self.assertEqual(client.retrieve("s", "q"), {"status": "partial"})
        self.assertEqual(len(opener.calls), 2)
        self.assertEqual(opener.calls[0][1], 3)

    def test_explicit_mutation_and_scoped_urls(self):
        opener = Opener([{"complete": False}, {"complete": True}])
        client = MemorySecurityClient("http://localhost:8088", "token", opener=opener)
        with self.assertRaises(ValueError):
            client.ingest("s", "c", persist=True)
        with self.assertRaises(ValueError):
            client.review("s", "d", action="approve")
        client.delete_session("session/foreign")
        client.delete_session("s", confirm=True)
        self.assertTrue(opener.calls[0][0].full_url.endswith("session%2Fforeign?dry_run=true"))
        self.assertTrue(opener.calls[1][0].full_url.endswith("s?dry_run=false"))
        with self.assertRaises(ValueError):
            MemorySecurityClient("http://public.example", "token")


if __name__ == "__main__":
    unittest.main()
