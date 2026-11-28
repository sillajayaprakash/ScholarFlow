"""Stage 10: /api/stats count accuracy tests.

Verifies total counts reflect full database totals rather than capped listing
limits, using an isolated temporary SQLite database. No production database is
touched.
"""

import http.client
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

_TEMP_DIR = tempfile.mkdtemp(prefix="scholarflow_stats_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "stats.db")
os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_TEMP_DIR, "stop.flag")
os.environ.pop("SCHOLARFLOW_HOST", None)
os.environ.pop("SCHOLARFLOW_PORT", None)

import server as sf  # noqa: E402
import db.repository as repo  # noqa: E402

# Counts chosen to exceed the previous list-based caps (500 papers, 50 briefs).
_PAPER_COUNT = 550
_BRIEF_COUNT = 60
_PLAN_COUNT = 25


class StatsCountAccuracyTests(unittest.TestCase):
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
        self._clear_tables()
        StatsCountAccuracyTests._seq = getattr(StatsCountAccuracyTests, "_seq", 0) + 1
        StatsCountAccuracyTests._call_seq = 0

    @staticmethod
    def _clear_tables():
        with repo.get_db_context() as conn:
            conn.execute("DELETE FROM reading_plans;")
            conn.execute("DELETE FROM weekly_briefs;")
            conn.execute("DELETE FROM papers;")

    @staticmethod
    def _db_path():
        return os.environ["DATABASE_PATH"]

    def _insert_papers(self, count, status="analyzed"):
        base = (StatsCountAccuracyTests._seq * 1000000) + (StatsCountAccuracyTests._call_seq * 10000)
        StatsCountAccuracyTests._call_seq += 1
        ids = []
        for i in range(count):
            pid = repo.insert_paper(
                title=f"Stats Paper {base + i}",
                authors="Tester",
                abstract="Abstract.",
                arxiv_id=f"25{base + i:010d}",
                source="arxiv",
                status=status,
            )
            ids.append(pid)
        return ids

    def _insert_plans(self, paper_ids, status="pending"):
        ids = []
        for pid in paper_ids:
            rid = repo.create_reading_plan(
                paper_id=pid,
                scheduled_date="2026-12-15",
                priority="medium",
                estimated_minutes=30,
                status=status,
            )
            ids.append(rid)
        return ids

    def _insert_briefs(self, count):
        ids = []
        for i in range(count):
            bid = repo.insert_weekly_brief(
                week_start=f"2026-{(i % 12) + 1:02d}-01",
                week_end=f"2026-{(i % 12) + 1:02d}-07",
                content="brief content",
                papers_analyzed=0,
            )
            ids.append(bid)
        return ids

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

    def test_paper_count_accurate_beyond_500_limit(self):
        """total_papers must reflect full DB even when >500 papers exist."""
        self._insert_papers(_PAPER_COUNT)
        self.assertEqual(repo.count_papers(), _PAPER_COUNT)
        status, _headers, raw = self.request("GET", "/api/stats")
        self.assertEqual(status, 200)
        stats = json.loads(raw)
        self.assertEqual(stats["total_papers"], _PAPER_COUNT)

    def test_brief_count_accurate_beyond_50_limit(self):
        """total_briefs must reflect full DB even when >50 briefs exist."""
        self._insert_briefs(_BRIEF_COUNT)
        self.assertEqual(repo.count_weekly_briefs(), _BRIEF_COUNT)
        status, _headers, raw = self.request("GET", "/api/stats")
        self.assertEqual(status, 200)
        stats = json.loads(raw)
        self.assertEqual(stats["total_briefs"], _BRIEF_COUNT)

    def test_plan_count_accurate(self):
        """total_plans must reflect full DB count."""
        paper_ids = self._insert_papers(_PLAN_COUNT, status="unread")
        self._insert_plans(paper_ids)
        self.assertEqual(repo.count_reading_plans(), _PLAN_COUNT)
        status, _headers, raw = self.request("GET", "/api/stats")
        self.assertEqual(status, 200)
        stats = json.loads(raw)
        self.assertEqual(stats["total_plans"], _PLAN_COUNT)

    def test_stats_response_shape_preserved(self):
        """Stats response retains all expected field names and types."""
        paper_ids = self._insert_papers(3)
        self._insert_plans(paper_ids[:2])
        self._insert_briefs(2)
        status, _headers, raw = self.request("GET", "/api/stats")
        self.assertEqual(status, 200)
        stats = json.loads(raw)
        self.assertIsInstance(stats["total_papers"], int)
        self.assertIsInstance(stats["analyzed_papers"], int)
        self.assertIsInstance(stats["total_plans"], int)
        self.assertIsInstance(stats["completed_plans"], int)
        self.assertIsInstance(stats["total_briefs"], int)
        self.assertIsInstance(stats["agent_status"], str)
        self.assertEqual(set(stats.keys()), {
            "total_papers", "analyzed_papers", "total_plans",
            "completed_plans", "total_briefs", "agent_status",
        })

    def test_empty_database_counts_are_zero(self):
        """All counts are zero when the database is empty."""
        status, _headers, raw = self.request("GET", "/api/stats")
        self.assertEqual(status, 200)
        stats = json.loads(raw)
        self.assertEqual(stats["total_papers"], 0)
        self.assertEqual(stats["analyzed_papers"], 0)
        self.assertEqual(stats["total_plans"], 0)
        self.assertEqual(stats["completed_plans"], 0)
        self.assertEqual(stats["total_briefs"], 0)

    def test_status_filtered_counts_are_accurate(self):
        """analyzed_papers and completed_plans filter by status correctly."""
        analyzed_ids = self._insert_papers(10, status="analyzed")
        self._insert_papers(5, status="unread")
        completed_plan_papers = self._insert_papers(7, status="unread")
        self._insert_plans(completed_plan_papers, status="completed")
        pending_plan_papers = self._insert_papers(3, status="unread")
        self._insert_plans(pending_plan_papers, status="pending")
        self.assertEqual(repo.count_papers(status="analyzed"), 10)
        self.assertEqual(repo.count_reading_plans(status="completed"), 7)
        status, _headers, raw = self.request("GET", "/api/stats")
        self.assertEqual(status, 200)
        stats = json.loads(raw)
        self.assertEqual(stats["total_papers"], 25)
        self.assertEqual(stats["analyzed_papers"], 10)
        self.assertEqual(stats["total_plans"], 10)
        self.assertEqual(stats["completed_plans"], 7)
