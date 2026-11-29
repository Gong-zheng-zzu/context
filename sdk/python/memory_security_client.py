"""Small synchronous client for the protected Agent memory API (stdlib only).

Credentials stay in memory. No implicit writes, approvals, or deletion retries.
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request


class MemoryAPIError(RuntimeError):
    def __init__(self, status, trace_id=""):
        self.status = status
        self.trace_id = trace_id
        super().__init__(f"Memory API request failed (HTTP {status})")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise MemoryAPIError(code)


class MemorySecurityClient:
    def __init__(self, base_url, token, *, timeout=15, source_id=None,
                 source_token=None, opener=None):
        url = urllib.parse.urlsplit(base_url)
        if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("Invalid API base URL")
        if url.scheme == "http" and url.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("Remote API connections require HTTPS")
        if not token or not 0 < timeout <= 60:
            raise ValueError("Token and a bounded timeout are required")
        if bool(source_id) != bool(source_token):
            raise ValueError("Source identity and integration token must be supplied together")
        self.base_url = base_url.rstrip("/")
        self._token = token
        self._source_id = source_id
        self._source_token = source_token
        self.timeout = timeout
        self._opener = opener or urllib.request.build_opener(_NoRedirect)

    def _request(self, method, path, payload=None, *, readonly=False):
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}
        if self._source_id:
            headers.update({"X-Memory-Source": self._source_id, "X-Memory-Source-Token": self._source_token})
        attempts = 2 if readonly else 1
        for attempt in range(attempts):
            request = urllib.request.Request(self.base_url + path, body, headers, method=method)
            try:
                with self._opener.open(request, timeout=self.timeout) as response:
                    data = response.read(4 * 1024 * 1024 + 1)
                    if len(data) > 4 * 1024 * 1024:
                        raise MemoryAPIError(502)
                    result = json.loads(data)
                    if not isinstance(result, dict):
                        raise MemoryAPIError(502)
                    return result  # partial/quarantined is evidence, never auto-success
            except urllib.error.HTTPError as error:
                status = error.code
                error.close()
                if readonly and status in (429, 502, 503, 504) and attempt + 1 < attempts:
                    time.sleep(0.1)
                    continue
                raise MemoryAPIError(status) from None
            except (urllib.error.URLError, TimeoutError):
                # The server may have committed a write before the disconnect.
                # Never resubmit a mutating request automatically.
                raise MemoryAPIError(0) from None

    def ingest(self, session_id, content, *, persist=False, doc_id=None, source_type="document"):
        if persist and not doc_id:
            raise ValueError("Persisted writes require a stable doc_id for explicit retries")
        return self._request("POST", "/api/v1/memory/ingest", {
            "session_id": session_id, "doc_id": doc_id, "content": content,
            "source_type": source_type, "persist": persist,
        })

    def retrieve(self, session_id, query, *, limit=5):
        return self._request("POST", "/api/v1/memory/retrieve", {
            "session_id": session_id, "query": query, "limit": limit,
        }, readonly=True)

    def redact_output(self, content):
        return self._request("POST", "/api/v1/memory/output-redact", {"content": content})

    def quarantine(self, session_id):
        return self._request("GET", "/api/v1/memory/quarantine?" +
                             urllib.parse.urlencode({"session_id": session_id}), readonly=True)

    def review(self, session_id, doc_id, *, action, confirm=False):
        if not confirm or action not in ("approve", "reject"):
            raise ValueError("Explicit approve/reject and confirm=True required")
        return self._request("POST", "/api/v1/memory/quarantine/" +
                             urllib.parse.quote(doc_id, safe="") + "/review", {
                                 "session_id": session_id, "action": action, "confirm": True})

    def delete_session(self, session_id, *, confirm=False):
        path = "/api/sessions/" + urllib.parse.quote(session_id, safe="")
        return self._request("DELETE", path + ("?dry_run=false" if confirm else "?dry_run=true"))
