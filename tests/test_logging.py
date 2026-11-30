"""Phase 6.8 Stage 2 request-ID and logging foundation tests.

Uses an isolated temporary database and in-process server. No external calls.
"""

import os
import re
import shutil
import tempfile
import threading
import unittest
import logging
from http.server import ThreadingHTTPServer

_TEMP_DIR = tempfile.mkdtemp(prefix="sf_logging_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "logging.db")
os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_TEMP_DIR, "stop.flag")
os.environ["SCHOLARFLOW_AUTH_MODE"] = "development"
os.environ.pop("SCHOLARFLOW_API_KEY", None)

import server as sf  # noqa: E402

_ORIG_DISCOVERY = sf.GLOBAL_ORCHESTRATOR.run_discovery_workflow
_ORIG_LIMITER = sf.GLOBAL_RATE_LIMITER

_HEX16 = re.compile(r"^[0-9a-f]{16}$")


def _fake_metrics():
    from types import SimpleNamespace

    return SimpleNamespace(
        status=SimpleNamespace(value="COMPLETED"),
        papers_fetched=0,
        papers_saved=0,
        duplicates_skipped=0,
        uncertain_flagged=0,
        errors_encountered=[],
        analyses_completed=0,
    )


class RequestIdTests(unittest.TestCase):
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

    def _request(self, method, path, headers=None, body=None):
        import http.client

        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        status = resp.status
        rid = resp.getheader("X-Request-ID")
        conn.close()
        return status, rid, data

    def test_get_has_request_id(self):
        status, rid, _ = self._request("GET", "/api/stats")
        self.assertEqual(status, 200)
        self.assertRegex(rid, _HEX16)

    def test_post_has_request_id(self):
        status, rid, _ = self._request(
            "POST", "/api/workflows/discovery",
            headers={"Content-Type": "application/json"},
            body=b"{}",
        )
        self.assertIn(status, (200, 400))
        self.assertRegex(rid, _HEX16)

    def test_ids_are_distinct(self):
        _, rid1, _ = self._request("GET", "/api/stats")
        _, rid2, _ = self._request("GET", "/api/stats")
        self.assertNotEqual(rid1, rid2)

    def test_client_id_not_trusted(self):
        _, rid, _ = self._request(
            "GET", "/api/stats", headers={"X-Request-ID": "deadbeefdeadbeef"}
        )
        self.assertNotEqual(rid, "deadbeefdeadbeef")
        self.assertRegex(rid, _HEX16)

    def test_error_response_has_request_id(self):
        status, rid, _ = self._request("GET", "/api/does-not-exist")
        self.assertEqual(status, 404)
        self.assertRegex(rid, _HEX16)

    def test_body_unchanged(self):
        status, rid, data = self._request("GET", "/api/stats")
        self.assertEqual(status, 200)
        self.assertIn(b'"total_papers"', data)

    def _capture(self, event_name="request_complete"):
        records = []
        received = threading.Event()

        class Capture(logging.Handler):
            def emit(self, record):
                records.append(record)
                if record.getMessage() == event_name:
                    received.set()

        handler = Capture()
        sf.LOGGER.addHandler(handler)
        self.addCleanup(lambda: sf.LOGGER.removeHandler(handler))
        return records, received

    def _wait_for(self, received):
        if not received.wait(2.0):
            self.fail("timed out after 2s waiting for the expected log record")

    def _completion_records(self, records, rid=None):
        matches = [r for r in records if r.getMessage() == "request_complete"]
        if rid is not None:
            matches = [r for r in matches if getattr(r, "request_id", None) == rid]
        return matches

    def test_completion_fields_and_correlation(self):
        records, received = self._capture()
        status, rid, _ = self._request("GET", "/api/stats?x=1")
        self._wait_for(received)
        done = self._completion_records(records, rid)
        self.assertEqual(len(done), 1)
        rec = done[0]
        self.assertEqual(rec.request_id, rid)
        self.assertEqual(rec.method, "GET")
        self.assertEqual(rec.status, status)
        self.assertGreaterEqual(rec.duration_ms, 0)
        self.assertNotIn("?", rec.path)

    def test_post_completion_logged(self):
        records, received = self._capture()
        _, rid, _ = self._request(
            "POST", "/api/workflows/discovery",
            headers={"Content-Type": "application/json"}, body=b"{}",
        )
        self._wait_for(received)
        done = self._completion_records(records, rid)
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0].method, "POST")

    def test_error_completion_and_event(self):
        records, received = self._capture()
        status, rid, _ = self._request("GET", "/api/does-not-exist")
        self._wait_for(received)
        done = self._completion_records(records, rid)
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0].status, 404)
        self.assertEqual(done[0].request_id, rid)
        self.assertFalse(
            [r for r in records if r.getMessage() == "request_error" and getattr(r, "request_id", None) == rid]
        )

    def test_unexpected_exception_logs_type_only(self):
        import db.repository as repo

        records, received = self._capture("request_error")
        original = repo.list_papers
        repo.list_papers = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("secret-token"))
        self.addCleanup(lambda: setattr(repo, "list_papers", original))
        status, rid, _ = self._request("GET", "/api/papers")
        self.assertEqual(status, 500)
        self._wait_for(received)
        errors = [
            r for r in records
            if r.getMessage() == "request_error" and getattr(r, "request_id", None) == rid
        ]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0].error_type, "RuntimeError")
        self.assertEqual(errors[0].request_id, rid)
        self.assertFalse(hasattr(errors[0], "message"))

    def test_path_truncated(self):
        records, received = self._capture()
        long_path = "/api/" + "a" * 500
        _, rid, _ = self._request("GET", long_path)
        self._wait_for(received)
        done = self._completion_records(records, rid)
        self.assertEqual(len(done), 1)
        self.assertLessEqual(len(done[0].path), 200)

    def test_formatter_json_and_no_duplicate_handlers(self):
        import json as _json
        import logging as _logging

        before = len(sf.LOGGER.handlers)
        sf._setup_logging()
        sf._setup_logging()
        self.assertEqual(len(sf.LOGGER.handlers), before)
        record = _logging.LogRecord("scholarflow", _logging.INFO, __file__, 1, "request_complete", None, None)
        record.request_id = "abc"
        payload = _json.loads(sf.JsonLogFormatter().format(record))
        self.assertEqual(payload["event"], "request_complete")
        self.assertIn("timestamp", payload)
        self.assertIn("level", payload)
        self.assertEqual(payload["request_id"], "abc")


if __name__ == "__main__":
    unittest.main()