"""Focused tests for Phase 6.3 Stage 4 hardening.

Covers:
- Idempotent analysis insertion (no duplicate rows on re-analysis).
- WorkflowBusyError type for concurrent-run rejection.
- Gemini client finite timeout configuration.
- Analysis provider timeout isolation and recovery.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from db.init_db import initialize_database
import db.repository as repo
import agent.orchestrator as orch
from agent.controller import SafetyController, AgentStatus, WorkflowBusyError
from tools.analysis_tool import PaperAnalysisOutput, _get_api_client
from tools.arxiv_tool import ArxivSearchResult


def _out(summary="S"):
    return PaperAnalysisOutput(
        summary=summary, research_problem="RP", methodology="M",
        key_findings="KF", limitations="L", contributions="C",
        relevance_explanation="RE", model_name="mock",
    )


class Stage4HardeningTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sf_stage4_")
        self.db = os.path.join(self.tmp, "test.db")
        initialize_database(self.db)

    def tearDown(self):
        for name in os.listdir(self.tmp):
            try:
                os.remove(os.path.join(self.tmp, name))
            except OSError:
                pass
        try:
            os.rmdir(self.tmp)
        except OSError:
            pass

    def _paper(self, arxiv_id="2600.00001"):
        return repo.insert_paper(
            title="T", authors="A", abstract="abs", arxiv_id=arxiv_id, db_path=self.db
        )

    # Step 1: duplicate analysis prevention
    def test_first_analysis_inserts(self):
        pid = self._paper()
        aid = repo.insert_analysis(pid, "s", "m", "kf", "l", "model", db_path=self.db)
        self.assertIsNotNone(aid)
        self.assertIsNotNone(repo.get_analysis_by_paper_id(pid, db_path=self.db))

    def test_reanalysis_no_duplicate_row(self):
        pid = self._paper()
        repo.insert_analysis(pid, "s1", "m", "kf", "l", "model", db_path=self.db)
        repo.insert_analysis(pid, "s2", "m", "kf", "l", "model", db_path=self.db)
        import sqlite3
        conn = sqlite3.connect(self.db)
        count = conn.execute("SELECT COUNT(*) FROM analyses WHERE paper_id=?", (pid,)).fetchone()[0]
        conn.close()
        self.assertEqual(count, 1)

    def test_reanalysis_is_deterministic_update(self):
        pid = self._paper()
        repo.insert_analysis(pid, "first", "m", "kf", "l", "model", db_path=self.db)
        repo.insert_analysis(pid, "second", "m", "kf", "l", "model", db_path=self.db)
        a = repo.get_analysis_by_paper_id(pid, db_path=self.db)
        self.assertEqual(a["summary"], "second")

    def test_existing_duplicates_handled_safely(self):
        pid = self._paper()
        repo.insert_analysis(pid, "a", "m", "kf", "l", "model", db_path=self.db)
        # Simulate pre-existing duplicate rows.
        import sqlite3
        conn = sqlite3.connect(self.db)
        conn.execute(
            "INSERT INTO analyses (paper_id, summary, methodology, key_findings, limitations, model_name) "
            "VALUES (?,?,?,?,?,?)",
            (pid, "dup", "m", "kf", "l", "model"),
        )
        conn.commit()
        conn.close()
        repo.insert_analysis(pid, "new", "m", "kf", "l", "model", db_path=self.db)
        conn = sqlite3.connect(self.db)
        count = conn.execute("SELECT COUNT(*) FROM analyses WHERE paper_id=?", (pid,)).fetchone()[0]
        conn.close()
        # No new row added beyond the pre-existing duplicates.
        self.assertEqual(count, 2)

    # Step 2: busy rejection type
    def test_busy_raises_workflow_busy_error(self):
        c = SafetyController()
        c.start_run("A")
        with self.assertRaises(WorkflowBusyError):
            c.start_run("B")
        self.assertTrue(issubclass(WorkflowBusyError, RuntimeError))
        c.finish_run(AgentStatus.COMPLETED)
        self.assertFalse(c.is_busy())

    # Step 3: timeout configuration
    def test_gemini_client_uses_finite_timeout(self):
        captured = {}

        class FakeClient:
            def __init__(self, **kwargs):
                captured.update(kwargs)

        import google.genai as genai
        old = genai.Client
        genai.Client = FakeClient
        old_key = os.environ.get("GEMINI_API_KEY")
        os.environ["GEMINI_API_KEY"] = "test-key"
        try:
            _get_api_client()
        finally:
            genai.Client = old
            if old_key is None:
                os.environ.pop("GEMINI_API_KEY", None)
            else:
                os.environ["GEMINI_API_KEY"] = old_key
        self.assertIn("http_options", captured)
        self.assertTrue(hasattr(captured["http_options"], "timeout"))
        self.assertGreater(captured["http_options"].timeout, 0)

    def test_analysis_timeout_isolated_and_recovers(self):
        pid = self._paper()
        c = SafetyController()
        o = orch.ScholarOrchestrator(controller=c, db_path=self.db)
        old = orch.analyze_paper_text
        orch.analyze_paper_text = lambda *a, **k: (_ for _ in ()).throw(TimeoutError("t"))
        try:
            m = o.run_analysis_workflow(paper_id=pid, max_papers=1)
        finally:
            orch.analyze_paper_text = old
        self.assertEqual(m.status, AgentStatus.COMPLETED)
        self.assertEqual(m.analyses_completed, 0)
        self.assertFalse(c.is_busy())
        # Recovery run succeeds.
        c2 = SafetyController()
        o2 = orch.ScholarOrchestrator(controller=c2, db_path=self.db)
        old = orch.analyze_paper_text
        orch.analyze_paper_text = lambda *a, **k: _out("ok")
        try:
            m2 = o2.run_analysis_workflow(paper_id=pid, max_papers=1)
        finally:
            orch.analyze_paper_text = old
        self.assertEqual(m2.status, AgentStatus.COMPLETED)
        self.assertEqual(m2.analyses_completed, 1)


if __name__ == "__main__":
    unittest.main()