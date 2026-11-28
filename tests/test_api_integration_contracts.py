"""Stage 13: API integration and contract tests.

Covers remaining read-only audit gaps:
- Paper GET success and analysis response shape
- Paper status filtering with valid status
- Reading-plan creation success and missing-paper behavior
- Weekly brief ordering and limit
- Agent status response shape
- Workflow 409 busy behavior
- Analysis input validation

Uses an isolated temporary SQLite database. No production database or external
services are touched.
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

_TEMP_DIR = tempfile.mkdtemp(prefix="scholarflow_api_contracts_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "api_contracts.db")
os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_TEMP_DIR, "stop.flag")
os.environ.pop("SCHOLARFLOW_HOST", None)
os.environ.pop("SCHOLARFLOW_PORT", None)

import server as sf  # noqa: E402
import db.repository as repo  # noqa: E402


def _make_completed_metrics():
    metrics = mock.Mock()
    metrics.status.value = "COMPLETED"
    metrics.errors_encountered = []
    return metrics


class ApiContractTests(unittest.TestCase):
    _arxiv_counter = 0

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
        ApiContractTests._arxiv_counter += 1

    def _next_arxiv(self):
        ApiContractTests._arxiv_counter += 1
        return f"2502.{ApiContractTests._arxiv_counter:05d}"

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

    def assert_error(self, status, raw, code):
        self.assertGreaterEqual(status, 400)
        payload = json.loads(raw)
        self.assertIn("error", payload)
        self.assertEqual(payload.get("code"), code)
        return payload

    def _insert_paper(self, status="unread"):
        return repo.insert_paper(
            title="Contract Test Paper",
            authors="Tester",
            abstract="Abstract for contract testing.",
            arxiv_id=self._next_arxiv(),
            source="arxiv",
            status=status,
        )

    # --- Paper GET success and analysis response shape ---

    def test_paper_get_success_with_analysis_shape(self):
        paper_id = self._insert_paper(status="analyzed")
        repo.insert_analysis(
            paper_id=paper_id,
            summary="Summary text",
            research_problem="Problem text",
            methodology="Method text",
            key_findings="Findings text",
            limitations="Limitations text",
            contributions="Contributions text",
            relevance_explanation="Relevance text",
            model_name="TestModel",
        )
        status, _headers, raw = self.request("GET", f"/api/papers/{paper_id}")
        self.assertEqual(status, 200)
        payload = json.loads(raw)
        self.assertEqual(payload["id"], paper_id)
        self.assertEqual(payload["status"], "analyzed")
        self.assertIsInstance(payload["analysis"], dict)
        self.assertEqual(payload["analysis"]["summary"], "Summary text")
        self.assertEqual(payload["analysis"]["model_name"], "TestModel")
        self.assertIn("created_at", payload["analysis"])

    def test_paper_get_without_analysis(self):
        paper_id = self._insert_paper(status="unread")
        status, _headers, raw = self.request("GET", f"/api/papers/{paper_id}")
        self.assertEqual(status, 200)
        payload = json.loads(raw)
        self.assertEqual(payload["id"], paper_id)
        self.assertIsNone(payload["analysis"])

    def test_paper_get_nonexistent_returns_404(self):
        status, _headers, raw = self.request("GET", "/api/papers/999999")
        self.assert_error(status, raw, "paper_not_found")
        self.assertEqual(status, 404)

    # --- Paper status filtering ---

    def test_paper_status_filter_returns_matching(self):
        self._insert_paper(status="analyzed")
        self._insert_paper(status="unread")
        self._insert_paper(status="analyzed")
        status, _headers, raw = self.request("GET", "/api/papers?status=analyzed")
        self.assertEqual(status, 200)
        papers = json.loads(raw)
        analyzed = [p for p in papers if p["status"] == "analyzed"]
        self.assertGreaterEqual(len(analyzed), 2)

    def test_paper_status_filter_returns_all_when_no_filter(self):
        self._insert_paper(status="analyzed")
        self._insert_paper(status="unread")
        status, _headers, raw = self.request("GET", "/api/papers")
        self.assertEqual(status, 200)
        papers = json.loads(raw)
        self.assertGreaterEqual(len(papers), 2)

    # --- Reading-plan creation success and missing-paper behavior ---

    def test_reading_plan_creation_success_response_shape(self):
        paper_id = self._insert_paper(status="unread")
        status, _headers, raw = self.request(
            "POST",
            "/api/reading-plans",
            body={"paper_id": paper_id, "scheduled_date": "2026-12-10", "priority": "high"},
        )
        self.assertEqual(status, 200)
        payload = json.loads(raw)
        self.assertIn("plan_id", payload)
        self.assertEqual(payload["paper_id"], paper_id)
        self.assertEqual(payload["scheduled_date"], "2026-12-10")
        self.assertEqual(payload["priority"], "high")
        self.assertEqual(payload["status"], "pending")

    def test_reading_plan_creation_missing_paper_returns_error(self):
        status, _headers, raw = self.request(
            "POST",
            "/api/reading-plans",
            body={"paper_id": 999999, "scheduled_date": "2026-12-10", "priority": "medium"},
        )
        self.assert_error(status, raw, "invalid_reading_plan")
        self.assertEqual(status, 400)

    def test_reading_plan_creation_missing_paper_id_field(self):
        status, _headers, raw = self.request(
            "POST",
            "/api/reading-plans",
            body={"scheduled_date": "2026-12-10", "priority": "medium"},
        )
        self.assert_error(status, raw, "invalid_integer")
        self.assertEqual(status, 400)

    # --- Weekly brief ordering and limit ---

    def test_weekly_briefs_ordered_by_week_start_desc(self):
        repo.insert_weekly_brief(
            week_start="2026-11-01", week_end="2026-11-07", content="First week", papers_analyzed=1
        )
        repo.insert_weekly_brief(
            week_start="2026-11-15", week_end="2026-11-21", content="Third week", papers_analyzed=3
        )
        repo.insert_weekly_brief(
            week_start="2026-11-08", week_end="2026-11-14", content="Second week", papers_analyzed=2
        )
        status, _headers, raw = self.request("GET", "/api/weekly-briefs")
        self.assertEqual(status, 200)
        briefs = json.loads(raw)
        self.assertEqual(len(briefs), 3)
        self.assertEqual(briefs[0]["week_start"], "2026-11-15")
        self.assertEqual(briefs[1]["week_start"], "2026-11-08")
        self.assertEqual(briefs[2]["week_start"], "2026-11-01")

    def test_weekly_briefs_respects_limit(self):
        for i in range(25):
            month = (i % 12) + 1
            day = (i % 28) + 1
            week = f"2026-{month:02d}-{day:02d}"
            repo.insert_weekly_brief(
                week_start=week, week_end=week, content=f"Brief {i}", papers_analyzed=i
            )
        status, _headers, raw = self.request("GET", "/api/weekly-briefs")
        self.assertEqual(status, 200)
        briefs = json.loads(raw)
        self.assertLessEqual(len(briefs), 20)

    # --- Agent status response shape ---

    def test_agent_status_response_shape(self):
        status, _headers, raw = self.request("GET", "/api/agent/status")
        self.assertEqual(status, 200)
        payload = json.loads(raw)
        self.assertIn("status", payload)
        self.assertIn("current_step", payload)
        self.assertIn("is_busy", payload)
        self.assertIn("metrics", payload)
        self.assertIn("logs", payload)
        metrics = payload["metrics"]
        self.assertIn("papers_fetched", metrics)
        self.assertIn("papers_saved", metrics)
        self.assertIn("duplicates_skipped", metrics)
        self.assertIn("analyses_completed", metrics)
        self.assertIn("errors", metrics)
        self.assertIsInstance(payload["is_busy"], bool)
        self.assertIsInstance(payload["logs"], list)

    # --- Workflow 409 busy behavior ---

    def test_discovery_returns_409_when_workflow_busy(self):
        with mock.patch.object(
            sf.GLOBAL_ORCHESTRATOR,
            "run_discovery_workflow",
            side_effect=sf.WorkflowBusyError("Another workflow is running"),
        ):
            status, _headers, raw = self.request(
                "POST",
                "/api/workflows/discovery",
                body={"topic": "AI", "max_papers": 5},
            )
        self.assertEqual(status, 409)
        payload = json.loads(raw)
        self.assertEqual(payload["code"], "workflow_busy")
        self.assertIn("error", payload)

    def test_analysis_returns_409_when_workflow_busy(self):
        with mock.patch.object(
            sf.GLOBAL_ORCHESTRATOR,
            "run_analysis_workflow",
            side_effect=sf.WorkflowBusyError("Another workflow is running"),
        ):
            status, _headers, raw = self.request(
                "POST",
                "/api/workflows/analysis",
                body={"paper_id": 1, "max_papers": 5},
            )
        self.assertEqual(status, 409)
        payload = json.loads(raw)
        self.assertEqual(payload["code"], "workflow_busy")

    # --- Analysis input validation ---

    def test_analysis_missing_paper_id_defaults_to_all(self):
        metrics = _make_completed_metrics()
        metrics.analyses_completed = 0
        with mock.patch.object(
            sf.GLOBAL_ORCHESTRATOR,
            "run_analysis_workflow",
            return_value=metrics,
        ) as run:
            status, _headers, raw = self.request(
                "POST",
                "/api/workflows/analysis",
                body={},
            )
        self.assertEqual(status, 200)
        run.assert_called_once()
        call_kwargs = run.call_args.kwargs
        self.assertIsNone(call_kwargs.get("paper_id"))

    def test_analysis_invalid_max_papers(self):
        status, _headers, raw = self.request(
            "POST",
            "/api/workflows/analysis",
            body={"max_papers": 0},
        )
        self.assert_error(status, raw, "invalid_integer")
        self.assertEqual(status, 400)

    def test_analysis_nonexistent_paper_runs_workflow(self):
        """Analysis API passes paper_id to orchestrator; nonexistent paper is
        handled by the workflow layer (returns 200 with 0 analyses)."""
        metrics = _make_completed_metrics()
        metrics.analyses_completed = 0
        with mock.patch.object(
            sf.GLOBAL_ORCHESTRATOR,
            "run_analysis_workflow",
            return_value=metrics,
        ) as run:
            status, _headers, raw = self.request(
                "POST",
                "/api/workflows/analysis",
                body={"paper_id": 999999, "max_papers": 1},
            )
        self.assertEqual(status, 200)
        run.assert_called_once_with(paper_id=999999, max_papers=1)


if __name__ == "__main__":
    unittest.main()
