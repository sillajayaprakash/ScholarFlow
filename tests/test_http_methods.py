"""HTTP method handling tests: HEAD and unsupported methods.

Uses an isolated temporary SQLite database and in-process server. No production
database, network, Gemini, or arXiv calls are made.
"""

import http.client
import json
import os
import re
import shutil
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

_HEX16 = re.compile(r"^[0-9a-f]{16}$")

_TEMP_DIR = tempfile.mkdtemp(prefix="scholarflow_httpmethods_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "httpmethods.db")
os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_TEMP_DIR, "stop.flag")
os.environ["SCHOLARFLOW_AUTH_MODE"] = "development"
os.environ.pop("SCHOLARFLOW_API_KEY", None)
os.environ.pop("SCHOLARFLOW_HOST", None)
os.environ.pop("SCHOLARFLOW_PORT", None)

import server as sf  # noqa: E402


class HttpMethodTests(unittest.TestCase):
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
        sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(10 ** 9, 60.0)

    def request(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        raw = response.read()
        headers_lc = {k.lower(): v for k, v in response.getheaders()}
        status = response.status
        conn.close()
        return status, headers_lc, raw

    def assert_security_headers(self, headers):
        for name in (
            "content-security-policy",
            "x-content-type-options",
            "x-frame-options",
            "referrer-policy",
            "permissions-policy",
        ):
            self.assertIn(name, headers, f"missing {name}")
        self.assertRegex(headers.get("x-request-id", ""), _HEX16, "missing X-Request-ID")

    # ---- HEAD ----

    def test_head_static_asset_returns_headers_only(self):
        status, headers, raw = self.request("HEAD", "/dashboard.html")
        self.assertEqual(status, 200)
        self.assertEqual(raw, b"", "HEAD response must not have a body")
        self.assert_security_headers(headers)

    def test_head_root_redirects_without_body(self):
        status, headers, raw = self.request("HEAD", "/")
        self.assertEqual(status, 302)
        self.assertEqual(raw, b"", "HEAD response must not have a body")
        self.assertEqual(headers.get("location"), "/dashboard.html")
        self.assert_security_headers(headers)

    def test_head_health_returns_headers_only(self):
        status, headers, raw = self.request("HEAD", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(raw, b"", "HEAD response must not have a body")
        self.assert_security_headers(headers)

    def test_head_requires_valid_host(self):
        status, headers, raw = self.request(
            "HEAD", "/dashboard.html", headers={"Host": "evil.example.com"}
        )
        self.assertEqual(status, 421)
        self.assert_security_headers(headers)

    def test_head_api_enforces_auth_when_required(self):
        sf.AUTH_MODE = "required"
        sf.API_KEY = "secret"
        sf.AUTH_ENABLED = True
        os.environ["SCHOLARFLOW_AUTH_MODE"] = "required"
        os.environ["SCHOLARFLOW_API_KEY"] = "secret"
        try:
            status, headers, raw = self.request("HEAD", "/api/stats")
            self.assertEqual(status, 401)
            self.assert_security_headers(headers)
        finally:
            sf.AUTH_MODE = "development"
            sf.API_KEY = None
            sf.AUTH_ENABLED = False
            os.environ["SCHOLARFLOW_AUTH_MODE"] = "development"
            os.environ.pop("SCHOLARFLOW_API_KEY", None)

    def test_head_api_in_development_returns_headers_only(self):
        status, headers, raw = self.request("HEAD", "/api/stats")
        self.assertEqual(status, 200)
        self.assertEqual(raw, b"", "HEAD response must not have a body")
        self.assert_security_headers(headers)

    # ---- Unsupported methods ----

    def test_put_rejected_with_405(self):
        status, headers, raw = self.request("PUT", "/api/stats")
        self.assertEqual(status, 405)
        self.assertEqual(headers.get("allow"), "GET, HEAD, POST")
        self.assert_security_headers(headers)
        payload = json.loads(raw)
        self.assertEqual(payload["code"], "method_not_allowed")

    def test_delete_rejected_with_405(self):
        status, headers, raw = self.request("DELETE", "/api/stats")
        self.assertEqual(status, 405)
        self.assertEqual(headers.get("allow"), "GET, HEAD, POST")
        self.assert_security_headers(headers)

    def test_patch_rejected_with_405(self):
        status, headers, raw = self.request("PATCH", "/api/stats")
        self.assertEqual(status, 405)
        self.assertEqual(headers.get("allow"), "GET, HEAD, POST")
        self.assert_security_headers(headers)

    def test_options_rejected_with_405(self):
        status, headers, raw = self.request("OPTIONS", "/api/stats")
        self.assertEqual(status, 405)
        self.assertEqual(headers.get("allow"), "GET, HEAD, POST")
        self.assert_security_headers(headers)

    def test_unsupported_method_requires_valid_host(self):
        status, headers, raw = self.request(
            "PUT", "/api/stats", headers={"Host": "evil.example.com"}
        )
        self.assertEqual(status, 421)
        self.assert_security_headers(headers)

    # ---- GET unchanged ----

    def test_get_static_asset_unchanged(self):
        status, headers, raw = self.request("GET", "/dashboard.html")
        self.assertEqual(status, 200)
        self.assertIn(b"<html", raw)
        self.assert_security_headers(headers)

    # ---- Directory listing stays inside public assets ----

    def test_directory_listing_public_assets_only(self):
        status, headers, raw = self.request("GET", "/static/")
        self.assertEqual(status, 200)
        self.assert_security_headers(headers)
        text = raw.decode("utf-8", errors="replace")
        self.assertIn("tailwind.css", text)


if __name__ == "__main__":
    unittest.main()