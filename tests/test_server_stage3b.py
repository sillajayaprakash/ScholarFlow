"""Stage 3B server security tests.

Uses an isolated temporary SQLite database and stop-state file. No production
database or runtime state is touched.
"""

import http.client
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock
from datetime import datetime

_TEMP_DIR = tempfile.mkdtemp(prefix="scholarflow_stage3b_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "stage3b.db")
os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_TEMP_DIR, "stop.flag")
os.environ.pop("SCHOLARFLOW_HOST", None)
os.environ.pop("SCHOLARFLOW_PORT", None)

import server as sf  # noqa: E402


class Stage3BServerTests(unittest.TestCase):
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

    def assert_error(self, response, code):
        status, _headers, raw = response
        self.assertGreaterEqual(status, 400)
        payload = json.loads(raw)
        self.assertIn("error", payload)
        self.assertEqual(payload.get("code"), code)
        return payload

    def test_01_default_host_is_localhost(self):
        old = os.environ.pop("SCHOLARFLOW_HOST", None)
        try:
            self.assertEqual(sf.resolve_host(), "127.0.0.1")
        finally:
            if old is not None:
                os.environ["SCHOLARFLOW_HOST"] = old

    def test_02_configurable_host_and_port(self):
        with mock.patch.dict(
            os.environ,
            {"SCHOLARFLOW_HOST": "127.0.0.1", "SCHOLARFLOW_PORT": "9123"},
        ):
            self.assertEqual(sf.resolve_host(), "127.0.0.1")
            self.assertEqual(sf.resolve_port(), 9123)
        self.assertEqual(sf.resolve_port("9124"), 9124)
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")

    def test_03_wildcard_cors_header_absent(self):
        _status, headers, _raw = self.request("GET", "/api/stats")
        self.assertIsNone(headers.get("Access-Control-Allow-Origin"))

    def test_04_invalid_json_returns_400(self):
        response = self.request(
            "POST",
            "/api/workflows/discovery",
            body=b'{"topic":',
            headers={"Content-Type": "application/json"},
        )
        self.assert_error(response, "invalid_json")

    def test_05_non_object_json_returns_400(self):
        for body in (b"[]", b'"text"', b"null"):
            response = self.request(
                "POST",
                "/api/workflows/discovery",
                body=body,
                headers={"Content-Type": "application/json"},
            )
            self.assert_error(response, "invalid_body")

    def test_06_oversized_body_returns_413(self):
        oversized = b'{"topic":"' + (b"a" * (sf.MAX_JSON_BODY_BYTES + 1)) + b'"}'
        response = self.request(
            "POST",
            "/api/workflows/discovery",
            body=oversized,
            headers={"Content-Type": "application/json"},
        )
        self.assert_error(response, "body_too_large")

    def test_07_invalid_content_type_returns_400(self):
        response = self.request(
            "POST",
            "/api/workflows/discovery",
            body='{"topic":"x"}',
            headers={"Content-Type": "text/plain"},
        )
        self.assert_error(response, "invalid_content_type")

    def test_08_invalid_ids_are_safe(self):
        response = self.request("GET", "/api/papers/not-an-int")
        self.assert_error(response, "invalid_integer")
        response = self.request("GET", "/api/papers/999999")
        self.assert_error(response, "paper_not_found")

    def test_09_invalid_max_papers_type_and_range(self):
        for value in ("abc", 0, 11, 1.5):
            response = self.request(
                "POST",
                "/api/workflows/discovery",
                body={"topic": "x", "max_papers": value},
            )
            self.assert_error(response, "invalid_integer")
        self.assertEqual(sf.ScholarFlowRequestHandler._require_max_papers(1), 1)
        self.assertEqual(sf.ScholarFlowRequestHandler._require_max_papers(10), 10)
        with self.assertRaises(sf.ApiValidationError):
            sf.ScholarFlowRequestHandler._require_max_papers(11)

    def test_10_invalid_status_priority_date_and_boolean(self):
        response = self.request("GET", "/api/papers?status=bogus")
        self.assert_error(response, "invalid_choice")

        response = self.request(
            "POST",
            "/api/reading-plans",
            body={
                "paper_id": 1,
                "scheduled_date": "2026-11-28",
                "priority": "urgent",
            },
        )
        self.assert_error(response, "invalid_choice")

        response = self.request(
            "POST",
            "/api/reading-plans",
            body={
                "paper_id": 1,
                "scheduled_date": "2026-13-01",
                "priority": "medium",
            },
        )
        self.assert_error(response, "invalid_date")

        response = self.request(
            "POST",
            "/api/papers/1/favorite",
            body={"is_favorite": "false"},
        )
        self.assert_error(response, "invalid_boolean")

    def test_10f_reading_plan_creation_defaults_to_current_date(self):
        paper_id = sf.repo.insert_paper(
            title="Default Date Plan",
            authors="Tester",
            abstract="Abstract.",
            arxiv_id="2502.88888",
            source="arxiv",
        )
        response = self.request(
            "POST",
            "/api/reading-plans",
            body={"paper_id": paper_id, "priority": "medium"},
        )
        self.assertEqual(response[0], 200)
        payload = json.loads(response[2])
        self.assertEqual(payload["scheduled_date"], datetime.now().date().isoformat())

    def test_10g_reading_plan_creation_preserves_explicit_date(self):
        paper_id = sf.repo.insert_paper(
            title="Explicit Date Plan",
            authors="Tester",
            abstract="Abstract.",
            arxiv_id="2502.88887",
            source="arxiv",
        )
        response = self.request(
            "POST",
            "/api/reading-plans",
            body={"paper_id": paper_id, "scheduled_date": "2026-06-15", "priority": "medium"},
        )
        self.assertEqual(response[0], 200)
        payload = json.loads(response[2])
        self.assertEqual(payload["scheduled_date"], "2026-06-15")

    def test_10h_reading_plan_creation_date_format_valid(self):
        paper_id = sf.repo.insert_paper(
            title="Date Format Plan",
            authors="Tester",
            abstract="Abstract.",
            arxiv_id="2502.88886",
            source="arxiv",
        )
        response = self.request(
            "POST",
            "/api/reading-plans",
            body={"paper_id": paper_id},
        )
        self.assertEqual(response[0], 200)
        payload = json.loads(response[2])
        date_str = payload["scheduled_date"]
        datetime.strptime(date_str, "%Y-%m-%d")

    def test_10b_favorite_existing_paper_success(self):
        paper_id = sf.repo.insert_paper(
            title="Favorite Test Paper",
            authors="Tester",
            abstract="Abstract.",
            arxiv_id="2502.99999",
            source="arxiv",
        )
        response = self.request(
            "POST",
            f"/api/papers/{paper_id}/favorite",
            body={"is_favorite": True},
        )
        self.assertEqual(response[0], 200)
        payload = json.loads(response[2])
        self.assertEqual(payload["success"], True)
        self.assertEqual(payload["is_favorite"], True)

    def test_10c_unfavorite_existing_paper_success(self):
        paper_id = sf.repo.insert_paper(
            title="Unfavorite Test Paper",
            authors="Tester",
            abstract="Abstract.",
            arxiv_id="2502.99998",
            source="arxiv",
        )
        response = self.request(
            "POST",
            f"/api/papers/{paper_id}/favorite",
            body={"is_favorite": False},
        )
        self.assertEqual(response[0], 200)
        payload = json.loads(response[2])
        self.assertEqual(payload["success"], True)
        self.assertEqual(payload["is_favorite"], False)

    def test_10d_favorite_nonexistent_paper_returns_404(self):
        response = self.request(
            "POST",
            "/api/papers/999999/favorite",
            body={"is_favorite": True},
        )
        self.assert_error(response, "paper_not_found")
        self.assertEqual(response[0], 404)

    def test_10e_unfavorite_nonexistent_paper_returns_404(self):
        response = self.request(
            "POST",
            "/api/papers/999999/favorite",
            body={"is_favorite": False},
        )
        self.assert_error(response, "paper_not_found")
        self.assertEqual(response[0], 404)

    def test_11_error_envelope_is_consistent(self):
        responses = [
            self.request("GET", "/api/papers/not-an-int"),
            self.request("GET", "/api/papers/999999"),
            self.request(
                "POST",
                "/api/workflows/discovery",
                body=b"{",
                headers={"Content-Type": "application/json"},
            ),
            self.request("POST", "/api/does-not-exist", body={}),
        ]
        for response in responses:
            payload = self.assert_error(response, payload_code(response))
            self.assertIsInstance(payload.get("error"), str)

    def test_12_errors_do_not_leak_stack_traces_or_paths(self):
        _status, _headers, raw = self.request(
            "POST",
            "/api/workflows/discovery",
            body=b"{",
            headers={"Content-Type": "application/json"},
        )
        self.assertNotIn("Traceback", raw)
        self.assertNotIn(_TEMP_DIR, raw)
        self.assertNotIn("GEMINI", raw)
        self.assertNotIn("DATABASE_PATH", raw)

    def test_13_valid_read_requests_still_work(self):
        for path in ("/api/stats", "/api/papers", "/api/agent/status", "/api/reading-plans", "/api/weekly-briefs"):
            status, _headers, raw = self.request("GET", path)
            self.assertEqual(status, 200, path)
            json.loads(raw)

    def test_14_workflow_bounds_remain_intact(self):
        self.assertEqual(sf.ScholarFlowRequestHandler._require_max_papers(10), 10)
        with self.assertRaises(sf.ApiValidationError):
            sf.ScholarFlowRequestHandler._require_max_papers(11)
        with self.assertRaises(sf.ApiValidationError):
            sf.ScholarFlowRequestHandler._require_max_papers(0)

    def test_15_stop_behavior_still_works(self):
        response = self.request("POST", "/api/agent/stop", body={})
        self.assertEqual(response[0], 200)
        self.assertTrue(sf.GLOBAL_SAFETY_CONTROLLER.is_stopped())
        status, _headers, raw = self.request("GET", "/api/agent/status")
        self.assertEqual(status, 200)
        json.loads(raw)

    def test_16_reset_requires_confirmation_then_works(self):
        self.request("POST", "/api/agent/stop", body={})
        response = self.request("POST", "/api/agent/reset", body={})
        self.assert_error(response, "confirmation_required")
        response = self.request("POST", "/api/agent/reset", body={"confirm": "true"})
        self.assert_error(response, "confirmation_required")
        response = self.request("POST", "/api/agent/reset", body={"confirm": True})
        self.assertEqual(response[0], 200)

    def test_17_empty_body_post_still_works(self):
        response = self.request("POST", "/api/workflows/brief")
        self.assertEqual(response[0], 200)

    def test_18_unexpected_exception_returns_safe_500(self):
        with mock.patch.object(sf.repo, "count_papers", side_effect=RuntimeError("secret /private/path")):
            status, _headers, raw = self.request("GET", "/api/stats")
        self.assertEqual(status, 500)
        payload = json.loads(raw)
        self.assertEqual(payload.get("code"), "internal_error")
        self.assertNotIn("secret", raw)
        self.assertNotIn("/private/path", raw)
        self.assertNotIn("Traceback", raw)

    @staticmethod
    def _completed_metrics():
        metrics = mock.Mock()
        metrics.status.value = "COMPLETED"
        metrics.errors_encountered = []
        return metrics

    def test_19_brief_without_dates_uses_backend_defaults(self):
        with mock.patch.object(
            sf.GLOBAL_ORCHESTRATOR,
            "run_weekly_brief_workflow",
            return_value=self._completed_metrics(),
        ) as run:
            response = self.request("POST", "/api/workflows/brief", body={})
        self.assertEqual(response[0], 200)
        run.assert_called_once_with(week_start=None, week_end=None)

    def test_20_brief_forwards_inclusive_date_range(self):
        with mock.patch.object(
            sf.GLOBAL_ORCHESTRATOR,
            "run_weekly_brief_workflow",
            return_value=self._completed_metrics(),
        ) as run:
            response = self.request(
                "POST",
                "/api/workflows/brief",
                body={"week_start": "2026-11-17", "week_end": "2026-11-23"},
            )
        self.assertEqual(response[0], 200)
        run.assert_called_once_with(week_start="2026-11-17", week_end="2026-11-23")

    def test_21_brief_accepts_one_date_for_existing_default_semantics(self):
        with mock.patch.object(
            sf.GLOBAL_ORCHESTRATOR,
            "run_weekly_brief_workflow",
            return_value=self._completed_metrics(),
        ) as run:
            response = self.request(
                "POST",
                "/api/workflows/brief",
                body={"week_start": "2026-11-17"},
            )
        self.assertEqual(response[0], 200)
        run.assert_called_once_with(week_start="2026-11-17", week_end=None)

    def test_22_brief_rejects_invalid_dates_and_reversed_range(self):
        response = self.request(
            "POST",
            "/api/workflows/brief",
            body={"week_start": "11/17/2026", "week_end": "2026-11-23"},
        )
        self.assert_error(response, "invalid_date")

        response = self.request(
            "POST",
            "/api/workflows/brief",
            body={"week_start": "2026-11-24", "week_end": "2026-11-23"},
        )
        self.assert_error(response, "invalid_date_range")


def payload_code(response):
    _status, _headers, raw = response
    try:
        return json.loads(raw).get("code")
    except Exception:
        return None


if __name__ == "__main__":
    unittest.main()