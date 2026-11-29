"""Stage 3.6 health endpoint tests.

Uses an isolated temporary SQLite database and stop-state file. No production
database, runtime state, Gemini, or arXiv is touched.
"""

import http.client
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

_TEMP_DIR = tempfile.mkdtemp(prefix="scholarflow_health_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "health.db")
os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_TEMP_DIR, "stop.flag")
os.environ.pop("SCHOLARFLOW_HOST", None)
os.environ.pop("SCHOLARFLOW_PORT", None)

import server as sf  # noqa: E402
import db.repository as repo  # noqa: E402


class HealthEndpointTests(unittest.TestCase):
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
        if sf.GLOBAL_SAFETY_CONTROLLER.is_stopped():
            sf.GLOBAL_SAFETY_CONTROLLER.reset_stop(authorized=True)

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        request_headers = dict(headers or {})
        payload = body
        if isinstance(body, (dict, list)):
            payload = json.dumps(body).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        elif isinstance(body, str):
            payload = body.encode("utf-8")
        conn.request(method, path, body=payload, headers=request_headers)
        response = conn.getresponse()
        raw = response.read().decode("utf-8")
        response_headers = dict(response.getheaders())
        status = response.status
        conn.close()
        return status, response_headers, raw

    def test_health_get_returns_200(self):
        status, _headers, raw = self.request("GET", "/health")
        self.assertEqual(status, 200)
        payload = json.loads(raw)
        self.assertEqual(payload, {"status": "ok", "service": "ScholarFlow"})

    def test_health_response_content_type_is_json(self):
        _status, headers, raw = self.request("GET", "/health")
        self.assertEqual(headers.get("Content-Type"), "application/json; charset=utf-8")
        json.loads(raw)  # must be valid JSON

    def test_health_response_exact_shape(self):
        _status, _headers, raw = self.request("GET", "/health")
        payload = json.loads(raw)
        self.assertSetEqual(set(payload.keys()), {"status", "service"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["service"], "ScholarFlow")

    def test_health_does_not_mutate_database(self):
        before_papers = repo.count_papers()
        before_briefs = repo.count_weekly_briefs()
        before_plans = repo.count_reading_plans()

        self.request("GET", "/health")

        self.assertEqual(repo.count_papers(), before_papers)
        self.assertEqual(repo.count_weekly_briefs(), before_briefs)
        self.assertEqual(repo.count_reading_plans(), before_plans)

    def test_health_exposes_no_secrets_or_internal_config(self):
        _status, _headers, raw = self.request("GET", "/health")
        self.assertNotIn("GEMINI", raw)
        self.assertNotIn("API_KEY", raw)
        self.assertNotIn("DATABASE_PATH", raw)
        self.assertNotIn("SCHOLARFLOW", raw)
        self.assertNotIn("Traceback", raw)


if __name__ == "__main__":
    unittest.main()
