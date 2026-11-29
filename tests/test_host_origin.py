"""Stage 7.3 Host & Origin validation tests.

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

_TEMP_DIR = tempfile.mkdtemp(prefix="scholarflow_hostorigin_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "hostorigin.db")
os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_TEMP_DIR, "stop.flag")
os.environ["SCHOLARFLOW_AUTH_MODE"] = "development"
os.environ.pop("SCHOLARFLOW_API_KEY", None)
os.environ.pop("SCHOLARFLOW_HOST", None)
os.environ.pop("SCHOLARFLOW_PORT", None)

import server as sf  # noqa: E402

_ORIG_DISCOVERY = sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow
_ORIG_LIMITER = sf.GLOBAL_RATE_LIMITER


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


class HostOriginTests(unittest.TestCase):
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
        sf.AUTH_MODE = "development"
        sf.AUTH_ENABLED = False

    def tearDown(self):
        sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow = _ORIG_DISCOVERY
        sf.GLOBAL_RATE_LIMITER = _ORIG_LIMITER
        sf.AUTH_MODE = "development"
        sf.AUTH_ENABLED = False
        os.environ["SCHOLARFLOW_AUTH_MODE"] = "development"
        os.environ.pop("SCHOLARFLOW_API_KEY", None)

    def request(self, method, path, body=None, headers=None, skip_host=False):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        req_headers = dict(headers or {})
        payload = body
        if isinstance(body, dict):
            payload = json.dumps(body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        if skip_host:
            conn.putrequest(method, path, skip_host=True)
            for k, v in req_headers.items():
                conn.putheader(k, v)
            if payload is not None:
                conn.putheader("Content-Length", str(len(payload)))
            conn.endheaders()
            if payload is not None:
                conn.send(payload)
        else:
            conn.request(method, path, body=payload, headers=req_headers)
        response = conn.getresponse()
        raw = response.read().decode("utf-8")
        result_headers = {k.lower(): v for k, v in response.getheaders()}
        status = response.status
        conn.close()
        return status, result_headers, raw

    def host(self, name="127.0.0.1"):
        return f"{name}:{self.port}"

    # ---- Host ----
    def test_valid_127_host(self):
        status, _, _ = self.request("GET", "/api/stats", headers={"Host": self.host()})
        self.assertEqual(status, 200)

    def test_valid_localhost_host(self):
        status, _, _ = self.request("GET", "/api/stats", headers={"Host": self.host("localhost")})
        self.assertEqual(status, 200)

    def test_unexpected_host_rejected(self):
        status, _, raw = self.request("GET", "/api/stats", headers={"Host": "evil.example.com"})
        self.assertEqual(status, 421)
        self.assertEqual(json.loads(raw)["code"], "invalid_host")

    def test_missing_host_rejected(self):
        status, _, raw = self.request("GET", "/api/stats", skip_host=True)
        self.assertEqual(status, 421)
        self.assertEqual(json.loads(raw)["code"], "invalid_host")

    def test_wrong_port_rejected(self):
        status, _, raw = self.request("GET", "/api/stats", headers={"Host": "127.0.0.1:9999"})
        self.assertEqual(status, 421)
        self.assertEqual(json.loads(raw)["code"], "invalid_host")

    def test_malformed_host_rejected(self):
        status, _, raw = self.request("GET", "/api/stats", headers={"Host": "127.0.0.1:abc"})
        self.assertEqual(status, 421)
        self.assertEqual(json.loads(raw)["code"], "invalid_host")

    # ---- Origin (POST) ----
    def test_same_origin_localhost_post(self):
        status, _, _ = self.request(
            "POST", "/api/workflows/discovery", {},
            headers={"Host": self.host("localhost"), "Origin": f"http://{self.host('localhost')}"},
        )
        self.assertEqual(status, 200)

    def test_same_origin_127_post(self):
        status, _, _ = self.request(
            "POST", "/api/workflows/discovery", {},
            headers={"Host": self.host(), "Origin": f"http://{self.host()}"},
        )
        self.assertEqual(status, 200)

    def test_missing_origin_allowed(self):
        status, _, _ = self.request("POST", "/api/workflows/discovery", {})
        self.assertEqual(status, 200)

    def test_foreign_origin_rejected(self):
        status, _, raw = self.request(
            "POST", "/api/workflows/discovery",
            headers={"Origin": "http://evil.example.com"},
        )
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(raw)["code"], "invalid_origin")

    def test_null_origin_rejected(self):
        status, _, raw = self.request("POST", "/api/workflows/discovery", headers={"Origin": "null"})
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(raw)["code"], "invalid_origin")

    def test_malformed_origin_rejected(self):
        status, _, raw = self.request("POST", "/api/workflows/discovery", headers={"Origin": "not a url"})
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(raw)["code"], "invalid_origin")

    def test_https_origin_rejected(self):
        status, _, raw = self.request("POST", "/api/workflows/discovery", headers={"Origin": f"https://{self.host()}"})
        self.assertEqual(status, 403)

    def test_port_mismatch_rejected(self):
        status, _, raw = self.request("POST", "/api/workflows/discovery", headers={"Origin": "http://127.0.0.1:9999"})
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(raw)["code"], "invalid_origin")

    def test_host_alias_mismatch_rejected(self):
        status, _, raw = self.request("POST", "/api/workflows/discovery", headers={"Host": self.host(), "Origin": "http://localhost:9999"})
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(raw)["code"], "invalid_origin")

    # ---- Compatibility ----
    def test_get_with_foreign_origin_unchanged(self):
        status, _, _ = self.request(
            "GET", "/api/stats", headers={"Origin": "http://evil.example.com"}
        )
        self.assertEqual(status, 200)

    def test_invalid_host_before_auth(self):
        sf.AUTH_MODE = "required"
        sf.API_KEY = "secret"
        sf.AUTH_ENABLED = True
        os.environ["SCHOLARFLOW_AUTH_MODE"] = "required"
        os.environ["SCHOLARFLOW_API_KEY"] = "secret"
        status, _, raw = self.request("POST", "/api/workflows/discovery", headers={"Host": "evil.example.com"})
        self.assertEqual(status, 421)
        self.assertEqual(json.loads(raw)["code"], "invalid_host")

    def test_invalid_origin_before_auth_and_rate_limit(self):
        sf.AUTH_MODE = "required"
        sf.API_KEY = "secret"
        sf.AUTH_ENABLED = True
        os.environ["SCHOLARFLOW_AUTH_MODE"] = "required"
        os.environ["SCHOLARFLOW_API_KEY"] = "secret"
        sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(1, 60.0)
        status, _, raw = self.request("POST", "/api/workflows/discovery", headers={"Origin": "http://evil.example.com"})
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(raw)["code"], "invalid_origin")
        # rate limit not consumed: a valid request still succeeds
        sf.AUTH_MODE = "development"
        sf.AUTH_ENABLED = False
        os.environ["SCHOLARFLOW_AUTH_MODE"] = "development"
        os.environ.pop("SCHOLARFLOW_API_KEY", None)
        sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(1, 60.0)
        ok, _, _ = self.request("POST", "/api/workflows/discovery", {})
        self.assertEqual(ok, 200)

    def test_valid_host_origin_follows_auth(self):
        sf.AUTH_MODE = "required"
        sf.API_KEY = "secret"
        sf.AUTH_ENABLED = True
        os.environ["SCHOLARFLOW_AUTH_MODE"] = "required"
        os.environ["SCHOLARFLOW_API_KEY"] = "secret"
        status, _, _ = self.request(
            "POST", "/api/workflows/discovery",
            headers={"Origin": f"http://{self.host()}"},
        )
        self.assertEqual(status, 401)

    def test_421_and_403_include_security_headers(self):
        s421, h421, _ = self.request("GET", "/api/stats", headers={"Host": "evil.example.com"})
        self.assertEqual(s421, 421)
        self.assertIn("x-content-type-options", h421)
        self.assertIn("content-security-policy-report-only", h421)
        s403, h403, _ = self.request("POST", "/api/workflows/discovery", headers={"Origin": "http://evil.example.com"})
        self.assertEqual(s403, 403)
        self.assertIn("x-frame-options", h403)


if __name__ == "__main__":
    unittest.main()