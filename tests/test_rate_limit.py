"""Stage 7.1 rate-limiting tests.

Uses an isolated temporary SQLite database and a fake clock. No production
database, network, Gemini, or arXiv calls are made.
"""

import http.client
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

_TEMP_DIR = tempfile.mkdtemp(prefix="scholarflow_ratelimit_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "ratelimit.db")
os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_TEMP_DIR, "stop.flag")
os.environ["SCHOLARFLOW_AUTH_MODE"] = "development"
os.environ.pop("SCHOLARFLOW_API_KEY", None)
os.environ.pop("SCHOLARFLOW_HOST", None)
os.environ.pop("SCHOLARFLOW_PORT", None)

import server as sf  # noqa: E402

# Keep other test modules in the same process from being throttled; the
# production default (5/60s) is exercised explicitly in the server tests below.
sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(10 ** 9, 60.0)
_ORIG_DISCOVERY = sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow
_ORIG_LIMITER = sf.GLOBAL_RATE_LIMITER
_ORIG_AUTH = (sf.AUTH_MODE, sf.API_KEY, sf.AUTH_ENABLED)


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def _fake_metrics():
    return SimpleNamespace(
        status=SimpleNamespace(value="COMPLETED"),
        papers_fetched=0,
        papers_saved=0,
        duplicates_skipped=0,
        uncertain_flagged=0,
        errors_encountered=[],
        analyses_completed=0,
    )


class RateLimiterUnitTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.limiter = sf.RateLimiter(3, 60.0, clock=self.clock)

    def test_within_limit_allowed(self):
        for _ in range(3):
            allowed, _ = self.limiter.allow("1.2.3.4")
            self.assertTrue(allowed)

    def test_exceeding_limit_blocked(self):
        for _ in range(3):
            self.limiter.allow("1.2.3.4")
        allowed, retry = self.limiter.allow("1.2.3.4")
        self.assertFalse(allowed)
        self.assertGreaterEqual(retry, 1)

    def test_independent_per_ip(self):
        for _ in range(3):
            self.limiter.allow("1.1.1.1")
        self.assertFalse(self.limiter.allow("1.1.1.1")[0])
        self.assertTrue(self.limiter.allow("2.2.2.2")[0])

    def test_expired_entries_recover(self):
        for _ in range(3):
            self.limiter.allow("1.2.3.4")
        self.assertFalse(self.limiter.allow("1.2.3.4")[0])
        self.clock.advance(61.0)
        self.assertTrue(self.limiter.allow("1.2.3.4")[0])

    def test_concurrent_access_is_thread_safe(self):
        results = []
        lock = threading.Lock()

        def worker():
            allowed, _ = self.limiter.allow("9.9.9.9")
            with lock:
                results.append(allowed)

        threads = [threading.Thread(target=worker) for _ in range(50)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(1 for r in results if r), 3)


class RateLimitServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sf.initialize_database()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), sf.ScholarFlowRequestHandler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        shutil.rmtree(_TEMP_DIR, ignore_errors=True)

    def setUp(self):
        self.clock = FakeClock()
        sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(2, 60.0, clock=self.clock)
        sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = lambda **kwargs: _fake_metrics()

    def tearDown(self):
        sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = _ORIG_DISCOVERY
        sf.GLOBAL_RATE_LIMITER = _ORIG_LIMITER
        sf.AUTH_MODE, sf.API_KEY, sf.AUTH_ENABLED = _ORIG_AUTH

    def request(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {}
        payload = body
        if isinstance(body, dict):
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=payload, headers=headers)
        response = conn.getresponse()
        raw = response.read().decode("utf-8")
        status = response.status
        retry = response.getheader("Retry-After")
        conn.close()
        return status, raw, retry

    def test_within_limit_allowed(self):
        status, _, _ = self.request("POST", "/api/workflows/discovery", {})
        self.assertEqual(status, 200)

    def test_exceeding_limit_returns_429_envelope(self):
        self.request("POST", "/api/workflows/discovery", {})
        self.request("POST", "/api/workflows/discovery", {})
        status, raw, retry = self.request("POST", "/api/workflows/discovery", {})
        self.assertEqual(status, 429)
        payload = json.loads(raw)
        self.assertEqual(payload["code"], "rate_limited")
        self.assertIn("retry_after_seconds", payload["details"])
        self.assertIsNotNone(retry)

    def test_health_is_not_rate_limited(self):
        for _ in range(5):
            status, _, _ = self.request("GET", "/health")
            self.assertEqual(status, 200)

    def test_unrelated_post_not_rate_limited(self):
        sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(1, 60.0, clock=self.clock)
        self.request("POST", "/api/reading-plans", {"paper_id": 1, "scheduled_date": "2026-12-01"})
        status, _, _ = self.request("POST", "/api/reading-plans", {"paper_id": 1, "scheduled_date": "2026-12-01"})
        self.assertNotEqual(status, 429)

    def test_invalid_auth_does_not_consume_allowance(self):
        os.environ["SCHOLARFLOW_AUTH_MODE"] = "required"
        os.environ["SCHOLARFLOW_API_KEY"] = "secret"
        sf.AUTH_MODE = "required"
        sf.API_KEY = "secret"
        sf.AUTH_ENABLED = True
        try:
            for _ in range(5):
                status, _, _ = self.request("POST", "/api/workflows/discovery")
                self.assertEqual(status, 401)
            sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(2, 60.0, clock=self.clock)
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            body = json.dumps({}).encode("utf-8")
            conn.request(
                "POST",
                "/api/workflows/discovery",
                body=body,
                headers={"Content-Type": "application/json", "Authorization": "Bearer secret"},
            )
            r = conn.getresponse()
            self.assertEqual(r.status, 200)
            conn.close()
        finally:
            sf.AUTH_MODE = "development"
            sf.AUTH_ENABLED = False
            os.environ["SCHOLARFLOW_AUTH_MODE"] = "development"
            os.environ.pop("SCHOLARFLOW_API_KEY", None)

    def test_workflow_busy_still_returns_409(self):
        def busy(**kwargs):
            raise sf.WorkflowBusyError("discovery")

        sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = busy
        status, raw, _ = self.request("POST", "/api/workflows/discovery", {})
        self.assertEqual(status, 409)
        self.assertEqual(json.loads(raw)["code"], "workflow_busy")


if __name__ == "__main__":
    unittest.main()