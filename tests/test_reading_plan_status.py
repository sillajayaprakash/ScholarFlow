"""Stage 3 reading-plan status endpoint tests.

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

_TEMP_DIR = tempfile.mkdtemp(prefix="scholarflow_status_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "status.db")
os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_TEMP_DIR, "stop.flag")
os.environ.pop("SCHOLARFLOW_HOST", None)
os.environ.pop("SCHOLARFLOW_PORT", None)

import server as sf  # noqa: E402
import db.repository as repo  # noqa: E402


class ReadingPlanStatusTests(unittest.TestCase):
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
        ReadingPlanStatusTests._seq = getattr(ReadingPlanStatusTests, "_seq", 0) + 1
        self.paper_id = repo.insert_paper(
            title="Status Test Paper",
            authors="Tester",
            abstract="Abstract.",
            arxiv_id=f"2502.{ReadingPlanStatusTests._seq:05d}",
            source="arxiv",
        )
        self.plan_id = repo.create_reading_plan(
            paper_id=self.paper_id,
            scheduled_date="2026-12-15",
            priority="medium",
            estimated_minutes=30,
        )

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
        conn.close()
        return status, raw

    def test_valid_status_update_persists(self):
        status, raw = self.request(
            "POST", f"/api/reading-plans/{self.plan_id}/status", {"status": "completed"}
        )
        self.assertEqual(status, 200)
        payload = json.loads(raw)
        self.assertTrue(payload["success"])
        self.assertEqual(payload["status"], "completed")
        plans = repo.list_reading_plans()
        match = [p for p in plans if p["plan_id"] == self.plan_id][0]
        self.assertEqual(match["plan_status"], "completed")

    def test_invalid_status_rejected(self):
        status, raw = self.request(
            "POST", f"/api/reading-plans/{self.plan_id}/status", {"status": "urgent"}
        )
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["code"], "invalid_choice")

    def test_missing_status_rejected(self):
        status, raw = self.request(
            "POST", f"/api/reading-plans/{self.plan_id}/status", {}
        )
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["code"], "invalid_choice")

    def test_nonexistent_plan_returns_404(self):
        status, raw = self.request(
            "POST", "/api/reading-plans/999999/status", {"status": "completed"}
        )
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(raw)["code"], "reading_plan_not_found")


if __name__ == "__main__":
    unittest.main()