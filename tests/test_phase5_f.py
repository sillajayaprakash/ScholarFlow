"""Phase 5F — Data Integrity tests (test-only).

Verifies actual SQLite state (raw queries) against the existing implementation.
Isolated temp DB + temp stop-state per test. External tools mocked only at the
orchestrator import sites. No production DB/stop-state access.
"""

import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import db.repository as repo
from db.init_db import initialize_database
from db.connection import get_db_context
from agent.controller import AgentStatus, SafetyController
from agent.orchestrator import ScholarOrchestrator
from tools.arxiv_tool import ArxivSearchResult, ArxivPaperMetadata
from tools.dedup_tool import DedupDecisionType, DedupResult


def _paper(arxiv_id, title="T"):
    return ArxivPaperMetadata(
        arxiv_id=arxiv_id, title=title, authors="A", abstract="Abs",
        published_date="2026-01-01", updated_date="2026-01-01",
        categories="cs.AI", paper_url=f"http://x/{arxiv_id}", pdf_url=f"http://x/{arxiv_id}.pdf")


def _search(papers):
    return ArxivSearchResult(query="q", total_results_returned=len(papers), papers=papers)


_JSON_OK = '{"summary":"s","research_problem":"p","methodology":"m","key_findings":"k","limitations":"l","contributions":"c","relevance_explanation":"r"}'


def _client_json(text):
    c = MagicMock()
    r = MagicMock()
    r.text = text
    c.models.generate_content.return_value = r
    return c


class Phase5FIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_phase5_f.db")
        self.state_path = os.path.join(self.temp_dir, "stop.flag")
        self._prev = os.environ.get("SCHOLARFLOW_STATE_PATH")
        os.environ["SCHOLARFLOW_STATE_PATH"] = self.state_path
        initialize_database(self.db_path)
        self.controller = SafetyController()
        self.orchestrator = ScholarOrchestrator(controller=self.controller, db_path=self.db_path)

    def tearDown(self):
        if self._prev is None:
            os.environ.pop("SCHOLARFLOW_STATE_PATH", None)
        else:
            os.environ["SCHOLARFLOW_STATE_PATH"] = self._prev
        for name in os.listdir(self.temp_dir):
            try:
                os.remove(os.path.join(self.temp_dir, name))
            except Exception:
                pass
        try:
            os.rmdir(self.temp_dir)
        except Exception:
            pass

    def _rows(self, sql, params=()):
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def _insert(self, arxiv_id="f.1", title="T"):
        return repo.insert_paper(title=title, authors="A", abstract="Abs",
                                 arxiv_id=arxiv_id, db_path=self.db_path)

    def _analysis_args(self):
        return dict(summary="s", methodology="m", key_findings="k",
                    limitations="l", model_name="gemini-2.5-flash")

    # 1. Duplicate arXiv ID insertion
    def test_duplicate_arxiv_id_rejected(self):
        first = self._insert("dup.1")
        second = self._insert("dup.1")
        self.assertIsNotNone(first)
        self.assertIsNone(second)
        self.assertEqual(len(self._rows("SELECT id FROM papers WHERE arxiv_id=?", ("dup.1",))), 1)

    # 2. Concurrent duplicate arXiv insertion (barrier, no sleeps)
    def test_concurrent_duplicate_arxiv_single_row(self):
        barrier = threading.Barrier(2)
        results = []
        lock = threading.Lock()

        def worker():
            barrier.wait()
            rid = repo.insert_paper(title="T", authors="A", abstract="Abs",
                                    arxiv_id="race.1", db_path=self.db_path)
            with lock:
                results.append(rid)

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(1 for r in results if r is not None), 1)
        self.assertEqual(len(self._rows("SELECT id FROM papers WHERE arxiv_id=?", ("race.1",))), 1)

    # 3. FK rejection for nonexistent paper analysis
    def test_fk_rejects_orphan_analysis(self):
        with self.assertRaises(sqlite3.IntegrityError):
            repo.insert_analysis(paper_id=999, db_path=self.db_path, **self._analysis_args())
        self.assertEqual(self._rows("SELECT id FROM analyses"), [])

    # 4. Idempotent re-analysis for one paper (updates existing row, no duplicate)
    def test_reanalysis_updates_existing_row_no_duplicate(self):
        pid = self._insert()
        repo.insert_analysis(paper_id=pid, db_path=self.db_path, **self._analysis_args())
        repo.insert_analysis(paper_id=pid, db_path=self.db_path, **self._analysis_args())
        self.assertEqual(len(self._rows("SELECT id FROM analyses WHERE paper_id=?", (pid,))), 1)

    # 5. Analysis insertion and paper status consistency
    def test_analysis_sets_paper_analyzed(self):
        pid = self._insert()
        repo.insert_analysis(paper_id=pid, db_path=self.db_path, **self._analysis_args())
        self.assertEqual(self._rows("SELECT status FROM papers WHERE id=?", (pid,))[0][0], "analyzed")
        self.assertEqual(len(self._rows("SELECT id FROM analyses WHERE paper_id=?", (pid,))), 1)

    # 6. Cascade deletion of paper -> analyses
    def test_cascade_delete_analyses(self):
        pid = self._insert()
        repo.insert_analysis(paper_id=pid, db_path=self.db_path, **self._analysis_args())
        self.assertTrue(repo.delete_paper(pid, db_path=self.db_path))
        self.assertEqual(self._rows("SELECT id FROM analyses WHERE paper_id=?", (pid,)), [])
        self.assertEqual(self._rows("SELECT id FROM papers WHERE id=?", (pid,)), [])

    # 7. Reading-plan integrity after paper deletion
    def test_reading_plan_integrity_after_delete(self):
        pid = self._insert()
        repo.create_reading_plan(paper_id=pid, scheduled_date="2026-12-01", db_path=self.db_path)
        self.assertEqual(len(self._rows("SELECT id FROM reading_plans WHERE paper_id=?", (pid,))), 1)
        repo.delete_paper(pid, db_path=self.db_path)
        self.assertEqual(self._rows("SELECT id FROM reading_plans WHERE paper_id=?", (pid,)), [])
        self.assertEqual(repo.list_reading_plans(db_path=self.db_path), [])

    # 8. Invalid paper status acceptance (documents current gap)
    def test_invalid_status_accepted_current_behavior(self):
        pid = self._insert()
        self.assertTrue(repo.update_paper_status(pid, "bogus", db_path=self.db_path))
        self.assertEqual(self._rows("SELECT status FROM papers WHERE id=?", (pid,))[0][0], "bogus")

    # 9. Negative reading-plan progress acceptance (documents current gap)
    def test_negative_progress_accepted_current_behavior(self):
        pid = self._insert()
        repo.create_reading_plan(paper_id=pid, scheduled_date="2026-12-01",
                                 progress_percent=-5, db_path=self.db_path)
        self.assertEqual(self._rows("SELECT progress_percent FROM reading_plans WHERE paper_id=?", (pid,))[0][0], -5)

    # 10. Title-only duplicate insertion behavior (no title dedup in insert_paper)
    def test_title_only_duplicate_current_behavior(self):
        a = self._insert("t.1", title="Same Title")
        b = self._insert("t.2", title="Same Title")
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertEqual(len(self._rows("SELECT id FROM papers WHERE title=?", ("Same Title",))), 2)

    # 11. Partial discovery failure with real DB persistence
    def test_partial_discovery_failure_persists_first(self):
        real_insert = repo.insert_paper
        calls = {"n": 0}

        def flaky(*a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                return real_insert(*a, **k)
            raise RuntimeError("db down")

        papers = [_paper("p.1", "A"), _paper("p.2", "B")]
        with patch("agent.orchestrator.search_arxiv", return_value=_search(papers)), \
             patch("agent.orchestrator.check_paper_duplicate",
                   return_value=DedupResult(decision=DedupDecisionType.NEW, reason="")), \
             patch("agent.orchestrator.repo.insert_paper", side_effect=flaky):
            m = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(m.status, AgentStatus.FAILED)
        rows = self._rows("SELECT arxiv_id FROM papers")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "p.1")

    # 12. Recovery and deduplication using the same paper ID
    def test_recovery_dedup_same_arxiv(self):
        self._insert("rec.1")
        with patch("agent.orchestrator.search_arxiv",
                   return_value=_search([_paper("rec.1")])):
            m = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(m.duplicates_skipped, 1)
        self.assertEqual(m.papers_saved, 0)
        self.assertEqual(len(self._rows("SELECT id FROM papers WHERE arxiv_id=?", ("rec.1",))), 1)

    # 13. Successful discovery count vs actual DB row count
    def test_success_counts_match_db(self):
        papers = [_paper("c.1", "A"), _paper("c.2", "B")]
        with patch("agent.orchestrator.search_arxiv", return_value=_search(papers)), \
             patch("agent.orchestrator.check_paper_duplicate",
                   return_value=DedupResult(decision=DedupDecisionType.NEW, reason="")):
            m = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(m.status, AgentStatus.COMPLETED)
        self.assertEqual(m.papers_saved, 2)
        self.assertEqual(len(self._rows("SELECT id FROM papers")), 2)

    # 14. Partial-failure counters vs persisted rows
    def test_partial_failure_counts_match_db(self):
        real_insert = repo.insert_paper
        calls = {"n": 0}

        def flaky(*a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                return real_insert(*a, **k)
            raise RuntimeError("db down")

        papers = [_paper("pf.1", "A"), _paper("pf.2", "B")]
        with patch("agent.orchestrator.search_arxiv", return_value=_search(papers)), \
             patch("agent.orchestrator.check_paper_duplicate",
                   return_value=DedupResult(decision=DedupDecisionType.NEW, reason="")), \
             patch("agent.orchestrator.repo.insert_paper", side_effect=flaky):
            m = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(m.papers_saved, 1)
        self.assertEqual(len(self._rows("SELECT id FROM papers")), 1)
        self.assertEqual(self.controller.cumulative_papers_saved, 1)

    # 15. Analysis insert failure leaves no analysis and no false analyzed status
    def test_analysis_insert_failure_no_persist(self):
        pid = self._insert()
        with patch("agent.orchestrator.repo.insert_analysis", side_effect=RuntimeError("db down")):
            m = self.orchestrator.run_analysis_workflow(paper_id=pid, client=_client_json(_JSON_OK))
        self.assertEqual(m.analyses_completed, 0)
        self.assertEqual(self._rows("SELECT id FROM analyses WHERE paper_id=?", (pid,)), [])
        self.assertEqual(self._rows("SELECT status FROM papers WHERE id=?", (pid,))[0][0], "unread")

    # 16. Weekly brief persistence and counts
    def test_weekly_brief_persistence(self):
        bid = repo.insert_weekly_brief("2026-01-01", "2026-01-07", "content",
                                       papers_analyzed=3, db_path=self.db_path)
        row = self._rows("SELECT content, papers_analyzed FROM weekly_briefs WHERE id=?", (bid,))[0]
        self.assertEqual(row[0], "content")
        self.assertEqual(row[1], 3)

    # 17. Agent log persistence and run ID linkage
    def test_agent_log_persistence(self):
        repo.insert_agent_log(run_id="run_x", event_type="search", tool_name="ArxivSearchTool",
                              message="m", status="success", db_path=self.db_path)
        rows = self._rows("SELECT run_id, status FROM agent_logs WHERE run_id=?", ("run_x",))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "success")

    # 18. Empty-string arXiv ID normalizes to NULL (documents current behavior)
    def test_empty_arxiv_id_current_behavior(self):
        pid = self._insert(arxiv_id="")
        self.assertIsNotNone(pid)
        self.assertIsNone(self._rows("SELECT arxiv_id FROM papers WHERE id=?", (pid,))[0][0])

    # 19. Reading-plan completion progress and timestamp
    def test_plan_completion_sets_progress_and_timestamp(self):
        pid = self._insert()
        plan_id = repo.create_reading_plan(paper_id=pid, scheduled_date="2026-12-01", db_path=self.db_path)
        repo.update_reading_plan_status(plan_id, "completed", db_path=self.db_path)
        row = self._rows(
            "SELECT progress_percent, completed_at FROM reading_plans WHERE id=?", (plan_id,))[0]
        self.assertEqual(row[0], 100)
        self.assertIsNotNone(row[1])

    # 20. Foreign keys enabled on each new connection
    def test_foreign_keys_enabled_per_connection(self):
        with get_db_context(self.db_path) as conn:
            fk = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        self.assertEqual(fk, 1)
        conn2 = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(conn2.execute("PRAGMA foreign_keys;").fetchone()[0], 0)
        finally:
            conn2.close()


if __name__ == "__main__":
    unittest.main()