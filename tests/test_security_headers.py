"""Stage 7.2 security headers tests.

Uses an isolated temporary SQLite database. No production database, network,
Gemini, or arXiv calls are made.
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

_TEMP_DIR = tempfile.mkdtemp(prefix="scholarflow_headers_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "headers.db")
os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_TEMP_DIR, "stop.flag")
os.environ["SCHOLARFLOW_AUTH_MODE"] = "development"
os.environ.pop("SCHOLARFLOW_API_KEY", None)
os.environ.pop("SCHOLARFLOW_HOST", None)
os.environ.pop("SCHOLARFLOW_PORT", None)

import server as sf  # noqa: E402

_ORIG_DISCOVERY = sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow
_ORIG_LIMITER = sf.GLOBAL_RATE_LIMITER

SECURITY_HEADER_NAMES = [
    "X-Content-Type-Options",
    "X-Frame-Options",
    "Referrer-Policy",
    "Permissions-Policy",
    "Content-Security-Policy",
]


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


class SecurityHeadersTests(unittest.TestCase):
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
        sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = lambda **kwargs: _fake_metrics()
        sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(10 ** 9, 60.0)

    def tearDown(self):
        sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = _ORIG_DISCOVERY
        sf.GLOBAL_RATE_LIMITER = _ORIG_LIMITER

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        req_headers = dict(headers or {})
        payload = body
        if isinstance(body, dict):
            payload = json.dumps(body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=payload, headers=req_headers)
        response = conn.getresponse()
        raw = response.read().decode("utf-8")
        result_headers = {k.lower(): v for k, v in response.getheaders()}
        status = response.status
        conn.close()
        return status, result_headers, raw

    def assert_security_headers(self, headers):
        for name in SECURITY_HEADER_NAMES:
            self.assertIn(name.lower(), headers, f"missing {name}")

    def test_api_json_security_headers(self):
        status, headers, _ = self.request("GET", "/api/stats")
        self.assertEqual(status, 200)
        self.assert_security_headers(headers)
        self.assertEqual(headers["cache-control"], "no-store")

    def test_health_security_headers(self):
        status, headers, _ = self.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assert_security_headers(headers)
        self.assertEqual(headers["cache-control"], "no-store")

    def test_static_html_security_headers_and_no_cache(self):
        status, headers, _ = self.request("GET", "/dashboard.html")
        self.assertEqual(status, 200)
        self.assert_security_headers(headers)
        self.assertEqual(headers["cache-control"], "no-cache")

    def test_error_404_security_headers(self):
        status, headers, _ = self.request("GET", "/api/does-not-exist")
        self.assertEqual(status, 404)
        self.assert_security_headers(headers)
        self.assertEqual(headers["cache-control"], "no-store")

    def test_unauthorized_401_security_headers(self):
        sf.AUTH_MODE = "required"
        sf.API_KEY = "secret"
        sf.AUTH_ENABLED = True
        os.environ["SCHOLARFLOW_AUTH_MODE"] = "required"
        os.environ["SCHOLARFLOW_API_KEY"] = "secret"
        try:
            status, headers, _ = self.request("POST", "/api/workflows/discovery")
            self.assertEqual(status, 401)
            self.assert_security_headers(headers)
            self.assertEqual(headers["cache-control"], "no-store")
        finally:
            sf.AUTH_MODE = "development"
            sf.AUTH_ENABLED = False
            os.environ["SCHOLARFLOW_AUTH_MODE"] = "development"
            os.environ.pop("SCHOLARFLOW_API_KEY", None)

    def test_rate_limited_429_security_headers(self):
        sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(1, 60.0)
        self.request("POST", "/api/workflows/discovery", {})
        status, headers, raw = self.request("POST", "/api/workflows/discovery", {})
        self.assertEqual(status, 429)
        self.assert_security_headers(headers)
        self.assertEqual(json.loads(raw)["code"], "rate_limited")
        self.assertEqual(headers["cache-control"], "no-store")

    def test_csp_is_enforcing_with_expected_directives(self):
        _, headers, _ = self.request("GET", "/api/stats")
        self.assertIn("content-security-policy", headers)
        self.assertNotIn("content-security-policy-report-only", headers)

        parsed = {}
        for segment in headers["content-security-policy"].split(";"):
            segment = segment.strip()
            if not segment:
                continue
            parts = segment.split()
            name, tokens = parts[0], parts[1:]
            self.assertNotIn(name, parsed, f"duplicate CSP directive: {name}")
            parsed[name] = frozenset(tokens)

        expected = {
            "default-src": frozenset({"'self'"}),
            "script-src": frozenset({"'self'"}),
            "style-src": frozenset({"'self'", "https://fonts.googleapis.com"}),
            "font-src": frozenset({"'self'", "https://fonts.gstatic.com"}),
            "img-src": frozenset({"'self'", "data:", "https://lh3.googleusercontent.com"}),
            "connect-src": frozenset({"'self'"}),
            "frame-ancestors": frozenset({"'none'"}),
            "base-uri": frozenset({"'self'"}),
            "form-action": frozenset({"'self'"}),
        }
        self.assertEqual(parsed, expected)

    def test_auth_and_rate_limit_behavior_unchanged(self):
        sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(2, 60.0)
        s1, _, _ = self.request("POST", "/api/workflows/discovery", {})
        s2, _, _ = self.request("POST", "/api/workflows/discovery", {})
        s3, _, _ = self.request("POST", "/api/workflows/discovery", {})
        self.assertEqual((s1, s2, s3), (200, 200, 429))


if __name__ == "__main__":
    unittest.main()