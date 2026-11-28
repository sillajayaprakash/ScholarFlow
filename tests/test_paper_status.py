"""Stage 4 paper-status endpoint tests.

Uses an isolated temporary SQLite database. No production database is touched.
"""

import http.client
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

_TEMP_DIR = tempfile.mkdtemp(prefix="scholarflow_paperstatus_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "paperstatus.db")
os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_TEMP_DIR, "stop.flag")
os.environ.pop("SCHOLARFLOW_HOST", None)
os.environ.pop("SCHOLARFLOW_PORT", None)

import server as sf  # noqa: E402
import db.repository as repo  # noqa: E402


class PaperStatusTests(unittest.TestCase):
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
        PaperStatusTests._seq = getattr(PaperStatusTests, "_seq", 0) + 1
        self.paper_id = repo.insert_paper(
            title="Paper Status Test",
            authors="Tester",
            abstract="Abstract.",
            arxiv_id=f"2503.{PaperStatusTests._seq:05d}",
            source="arxiv",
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
            "POST", f"/api/papers/{self.paper_id}/status", {"status": "reading"}
        )
        self.assertEqual(status, 200)
        payload = json.loads(raw)
        self.assertTrue(payload["success"])
        self.assertEqual(payload["status"], "reading")
        paper = repo.get_paper_by_id(self.paper_id)
        self.assertEqual(paper["status"], "reading")

    def test_all_user_selectable_statuses_persist(self):
        for target in ["unread", "reading", "analyzed", "archived"]:
            with self.subTest(status=target):
                status, raw = self.request(
                    "POST", f"/api/papers/{self.paper_id}/status", {"status": target}
                )
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(raw)["status"], target)
                self.assertEqual(repo.get_paper_by_id(self.paper_id)["status"], target)

    def test_archived_and_analyzed_status_persist_across_reads(self):
        for target in ["archived", "analyzed"]:
            with self.subTest(status=target):
                status, _ = self.request(
                    "POST", f"/api/papers/{self.paper_id}/status", {"status": target}
                )
                self.assertEqual(status, 200)
                listed = [
                    p for p in repo.list_papers(limit=100)
                    if p["id"] == self.paper_id
                ][0]
                self.assertEqual(listed["status"], target)

    def test_invalid_status_rejected(self):
        status, raw = self.request(
            "POST", f"/api/papers/{self.paper_id}/status", {"status": "bogus"}
        )
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["code"], "invalid_choice")

    def test_missing_status_rejected(self):
        status, raw = self.request("POST", f"/api/papers/{self.paper_id}/status", {})
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["code"], "invalid_choice")

    def test_nonexistent_paper_returns_404(self):
        status, raw = self.request(
            "POST", "/api/papers/999999/status", {"status": "reading"}
        )
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(raw)["code"], "paper_not_found")

    def test_invalid_paper_id_rejected(self):
        status, raw = self.request(
            "POST", "/api/papers/0/status", {"status": "reading"}
        )
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["code"], "invalid_integer")

    def test_set_quarantined_via_api_is_rejected(self):
        status, raw = self.request(
            "POST", f"/api/papers/{self.paper_id}/status", {"status": "quarantined"}
        )
        self.assertEqual(status, 403)
        payload = json.loads(raw)
        self.assertEqual(payload["code"], "protected_status")
        self.assertEqual(payload["details"]["reason"], "system_managed_status")
        # The paper must remain in its original (unread) state.
        paper = repo.get_paper_by_id(self.paper_id)
        self.assertEqual(paper["status"], "unread")

    def test_change_quarantined_paper_via_api_is_rejected(self):
        # Use the trusted internal pathway to quarantine the paper.
        repo.update_paper_status(self.paper_id, "quarantined")
        self.assertEqual(repo.get_paper_by_id(self.paper_id)["status"], "quarantined")

        status, raw = self.request(
            "POST", f"/api/papers/{self.paper_id}/status", {"status": "reading"}
        )
        self.assertEqual(status, 403)
        payload = json.loads(raw)
        self.assertEqual(payload["code"], "protected_status")
        self.assertEqual(payload["details"]["reason"], "paper_is_quarantined")
        # The paper must remain quarantined.
        self.assertEqual(repo.get_paper_by_id(self.paper_id)["status"], "quarantined")


if __name__ == "__main__":
    unittest.main()