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

    def _stored_plan(self):
        plans = repo.list_reading_plans()
        return [p for p in plans if p["plan_id"] == self.plan_id][0]

    def test_status_only_request_preserves_progress_and_notes(self):
        repo.update_reading_plan_status(
            self.plan_id, "in_progress", progress_percent=35, notes="Existing note"
        )

        status, raw = self.request(
            "POST", f"/api/reading-plans/{self.plan_id}/status", {"status": "completed"}
        )

        self.assertEqual(status, 200)
        stored = self._stored_plan()
        self.assertEqual(stored["plan_status"], "completed")
        self.assertEqual(stored["progress_percent"], 100)
        self.assertEqual(stored["notes"], "Existing note")

    def test_progress_update_persists(self):
        status, raw = self.request(
            "POST",
            f"/api/reading-plans/{self.plan_id}/status",
            {"status": "in_progress", "progress_percent": 40},
        )

        self.assertEqual(status, 200)
        stored = self._stored_plan()
        self.assertEqual(stored["plan_status"], "in_progress")
        self.assertEqual(stored["progress_percent"], 40)
        self.assertIsNone(stored["notes"])

    def test_notes_update_persists(self):
        status, raw = self.request(
            "POST",
            f"/api/reading-plans/{self.plan_id}/status",
            {"status": "in_progress", "notes": "Read section 2"},
        )

        self.assertEqual(status, 200)
        stored = self._stored_plan()
        self.assertEqual(stored["plan_status"], "in_progress")
        self.assertEqual(stored["notes"], "Read section 2")
        self.assertEqual(stored["progress_percent"], 0)

    def test_combined_status_progress_and_notes_update_persists(self):
        status, raw = self.request(
            "POST",
            f"/api/reading-plans/{self.plan_id}/status",
            {"status": "in_progress", "progress_percent": 65, "notes": "Halfway through"},
        )

        self.assertEqual(status, 200)
        stored = self._stored_plan()
        self.assertEqual(stored["plan_status"], "in_progress")
        self.assertEqual(stored["progress_percent"], 65)
        self.assertEqual(stored["notes"], "Halfway through")

    def test_invalid_progress_values_rejected_without_partial_update(self):
        repo.update_reading_plan_status(
            self.plan_id, "pending", progress_percent=10, notes="Original note"
        )
        cases = [-1, 101, 1.5, "abc", None, True]
        for value in cases:
            with self.subTest(progress_percent=value):
                status, raw = self.request(
                    "POST",
                    f"/api/reading-plans/{self.plan_id}/status",
                    {"status": "completed", "progress_percent": value, "notes": "Changed"},
                )
                self.assertEqual(status, 400)
                self.assertEqual(json.loads(raw)["code"], "invalid_integer")
                stored = self._stored_plan()
                self.assertEqual(stored["plan_status"], "pending")
                self.assertEqual(stored["progress_percent"], 10)
                self.assertEqual(stored["notes"], "Original note")

    def test_invalid_notes_values_rejected_without_partial_update(self):
        repo.update_reading_plan_status(
            self.plan_id, "pending", progress_percent=10, notes="Original note"
        )
        cases = [42, ["note"], {"text": "note"}, "x" * 5001]
        for value in cases:
            with self.subTest(notes=value):
                status, raw = self.request(
                    "POST",
                    f"/api/reading-plans/{self.plan_id}/status",
                    {"status": "completed", "progress_percent": 90, "notes": value},
                )
                self.assertEqual(status, 400)
                self.assertEqual(json.loads(raw)["code"], "invalid_string")
                stored = self._stored_plan()
                self.assertEqual(stored["plan_status"], "pending")
                self.assertEqual(stored["progress_percent"], 10)
                self.assertEqual(stored["notes"], "Original note")

    def test_nonexistent_plan_with_progress_and_notes_returns_404(self):
        status, raw = self.request(
            "POST",
            "/api/reading-plans/999999/status",
            {"status": "in_progress", "progress_percent": 50, "notes": "No plan"},
        )
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(raw)["code"], "reading_plan_not_found")

    def test_completed_without_progress_sets_full_progress(self):
        status, raw = self.request(
            "POST", f"/api/reading-plans/{self.plan_id}/status", {"status": "completed"}
        )

        self.assertEqual(status, 200)
        stored = self._stored_plan()
        self.assertEqual(stored["progress_percent"], 100)
        self.assertIsNotNone(stored["completed_at"])

    def test_empty_notes_are_allowed(self):
        repo.update_reading_plan_status(self.plan_id, "in_progress", notes="Existing note")

        status, raw = self.request(
            "POST",
            f"/api/reading-plans/{self.plan_id}/status",
            {"status": "in_progress", "notes": ""},
        )

        self.assertEqual(status, 200)
        self.assertEqual(self._stored_plan()["notes"], "")

    def test_completed_sets_completed_at_and_full_progress(self):
        status, raw = self.request(
            "POST", f"/api/reading-plans/{self.plan_id}/status", {"status": "completed"}
        )
        self.assertEqual(status, 200)
        stored = self._stored_plan()
        self.assertEqual(stored["plan_status"], "completed")
        self.assertEqual(stored["progress_percent"], 100)
        self.assertIsNotNone(stored["completed_at"])

    def test_reopen_to_in_progress_clears_completion_and_resets_progress(self):
        repo.update_reading_plan_status(self.plan_id, "completed")

        status, raw = self.request(
            "POST", f"/api/reading-plans/{self.plan_id}/status", {"status": "in_progress"}
        )
        self.assertEqual(status, 200)
        stored = self._stored_plan()
        self.assertEqual(stored["plan_status"], "in_progress")
        self.assertIsNone(stored["completed_at"])
        self.assertEqual(stored["progress_percent"], 0)

    def test_reopen_to_pending_clears_completion_and_resets_progress(self):
        repo.update_reading_plan_status(self.plan_id, "completed")

        status, raw = self.request(
            "POST", f"/api/reading-plans/{self.plan_id}/status", {"status": "pending"}
        )
        self.assertEqual(status, 200)
        stored = self._stored_plan()
        self.assertEqual(stored["plan_status"], "pending")
        self.assertIsNone(stored["completed_at"])
        self.assertEqual(stored["progress_percent"], 0)

    def test_reopen_with_explicit_progress_honors_supplied_value(self):
        repo.update_reading_plan_status(self.plan_id, "completed")

        status, raw = self.request(
            "POST",
            f"/api/reading-plans/{self.plan_id}/status",
            {"status": "in_progress", "progress_percent": 42},
        )
        self.assertEqual(status, 200)
        stored = self._stored_plan()
        self.assertEqual(stored["plan_status"], "in_progress")
        self.assertIsNone(stored["completed_at"])
        self.assertEqual(stored["progress_percent"], 42)

    def test_pending_to_in_progress_preserves_progress(self):
        repo.update_reading_plan_status(self.plan_id, "pending", progress_percent=30)

        status, raw = self.request(
            "POST", f"/api/reading-plans/{self.plan_id}/status", {"status": "in_progress"}
        )
        self.assertEqual(status, 200)
        stored = self._stored_plan()
        self.assertEqual(stored["plan_status"], "in_progress")
        self.assertEqual(stored["progress_percent"], 30)

    def test_in_progress_to_pending_preserves_progress(self):
        repo.update_reading_plan_status(self.plan_id, "in_progress", progress_percent=70)

        status, raw = self.request(
            "POST", f"/api/reading-plans/{self.plan_id}/status", {"status": "pending"}
        )
        self.assertEqual(status, 200)
        stored = self._stored_plan()
        self.assertEqual(stored["plan_status"], "pending")
        self.assertEqual(stored["progress_percent"], 70)

    def test_notes_preserved_during_status_only_reopening(self):
        repo.update_reading_plan_status(self.plan_id, "completed", notes="Original note")

        status, raw = self.request(
            "POST", f"/api/reading-plans/{self.plan_id}/status", {"status": "in_progress"}
        )
        self.assertEqual(status, 200)
        stored = self._stored_plan()
        self.assertEqual(stored["plan_status"], "in_progress")
        self.assertEqual(stored["notes"], "Original note")
        self.assertIsNone(stored["completed_at"])
        self.assertEqual(stored["progress_percent"], 0)


if __name__ == "__main__":
    unittest.main()