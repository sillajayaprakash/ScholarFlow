"""Phase 5D Stage 1 — SafetyController primitive tests.

Isolated: temporary state directory via SCHOLARFLOW_STATE_PATH, no production
stop file, no databases, no external services.
"""

import json
import os
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from agent.controller import (
    AgentStatus,
    ControllerStoppedError,
    SafetyController,
    ToolDeniedError,
)
from agent.orchestrator import ScholarOrchestrator
from db.init_db import initialize_database
import db.repository as repo
from tools.arxiv_tool import ArxivSearchResult, ArxivPaperMetadata
from tools.dedup_tool import DedupDecisionType, DedupResult


class ControllerStage1Tests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.state_path = os.path.join(self.temp_dir, "stop.flag")
        self._prev_env = os.environ.get("SCHOLARFLOW_STATE_PATH")
        os.environ["SCHOLARFLOW_STATE_PATH"] = self.state_path
        self.controller = SafetyController()

    def tearDown(self):
        if self._prev_env is None:
            os.environ.pop("SCHOLARFLOW_STATE_PATH", None)
        else:
            os.environ["SCHOLARFLOW_STATE_PATH"] = self._prev_env
        for name in os.listdir(self.temp_dir):
            try:
                os.remove(os.path.join(self.temp_dir, name))
            except Exception:
                pass
        try:
            os.rmdir(self.temp_dir)
        except Exception:
            pass

    # F1 — step limit
    def test_step_limit_exactly_100_allowed_101_denied(self):
        self.controller.start_run("Test")
        for _ in range(100):
            self.assertTrue(self.controller.consume_step("step"))
        self.assertFalse(self.controller.consume_step("step"))
        self.assertEqual(self.controller.get_current_metrics().status, AgentStatus.LIMIT_REACHED)
        self.assertEqual(self.controller.get_current_metrics().steps_used, 100)

    def test_no_counter_reset_within_run(self):
        self.controller.start_run("Test")
        for _ in range(100):
            self.controller.consume_step("step")
        # Further attempts never reset or allow more steps.
        self.assertFalse(self.controller.consume_step("step"))
        self.assertEqual(self.controller.get_current_metrics().steps_used, 100)

    # F6 — cumulative reservation
    def test_cumulative_reservation_rejected_at_limit(self):
        for _ in range(SafetyController.SESSION_MAX_PAPERS):
            self.assertTrue(self.controller.reserve_paper_slot())
        self.assertFalse(self.controller.reserve_paper_slot())
        self.assertEqual(self.controller.cumulative_papers_saved,
                         SafetyController.SESSION_MAX_PAPERS)

    def test_failed_insert_releases_reservation(self):
        self.assertTrue(self.controller.reserve_paper_slot())
        self.assertEqual(self.controller.cumulative_papers_saved, 1)
        self.controller.release_paper_slot()
        self.assertEqual(self.controller.cumulative_papers_saved, 0)
        self.assertTrue(self.controller.reserve_paper_slot())

    def test_concurrent_reservations_cannot_exceed_cap(self):
        successes = []
        lock = threading.Lock()

        def worker():
            while True:
                ok = self.controller.reserve_paper_slot()
                if not ok:
                    return
                with lock:
                    successes.append(1)

        threads = [threading.Thread(target=worker) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(successes), SafetyController.SESSION_MAX_PAPERS)
        self.assertEqual(self.controller.cumulative_papers_saved,
                         SafetyController.SESSION_MAX_PAPERS)

    # F4 — start rejection
    def test_start_run_rejected_when_stopped(self):
        self.controller.emergency_stop("test stop")
        with self.assertRaises(ControllerStoppedError):
            self.controller.start_run("Blocked")

    # F5 — allowlist
    def test_unknown_tool_denied(self):
        with self.assertRaises(ToolDeniedError):
            self.controller.authorize_tool("rm_rf_root")
        self.assertTrue(self.controller.authorize_tool("search_arxiv"))

    # F2/F7 — stop applied before audit; audit failure cannot undo stop
    def test_stop_remains_active_if_audit_sink_raises(self):
        def bad_sink(event_type, run_id, metadata):
            raise RuntimeError("sink down")
        self.controller.set_audit_sink(bad_sink)
        self.controller.start_run("Test")
        self.controller.emergency_stop("boom")
        self.assertTrue(self.controller.is_stopped())
        self.assertEqual(self.controller.get_current_metrics().status, AgentStatus.STOPPED)

    def test_emergency_stop_applied_before_audit(self):
        events = []
        self.controller.set_audit_sink(lambda e, r, m: events.append(e))
        self.controller.emergency_stop("reason")
        self.assertIn("emergency_stop", events)

    # F3 — persistence
    def test_stop_survives_reinitialization(self):
        self.controller.emergency_stop("persist me")
        restarted = SafetyController()
        self.assertTrue(restarted.is_stopped())

    def test_corrupted_state_fails_safe(self):
        with open(self.state_path, "w", encoding="utf-8") as handle:
            handle.write("{not valid json")
        restarted = SafetyController()
        self.assertTrue(restarted.is_stopped())

    def test_state_file_written_atomically(self):
        self.controller.emergency_stop("atomic")
        self.assertTrue(os.path.isfile(self.state_path))
        with open(self.state_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertTrue(data["stopped"])
        self.assertFalse(os.path.isfile(self.state_path + ".tmp"))

    # Recovery
    def test_recovery_requires_explicit_confirmation(self):
        self.controller.emergency_stop("x")
        self.assertFalse(self.controller.reset_stop(authorized=False))
        self.assertTrue(self.controller.is_stopped())
        self.assertTrue(self.controller.reset_stop(authorized=True))
        self.assertFalse(self.controller.is_stopped())

    def test_no_auto_reset_on_reinit_or_finish(self):
        self.controller.emergency_stop("x")
        self.controller.finish_run(AgentStatus.COMPLETED)
        restarted = SafetyController()
        self.assertTrue(restarted.is_stopped())
        with self.assertRaises(ControllerStoppedError):
            restarted.start_run("Blocked")

    # Audit events
    def test_audit_events_recorded(self):
        events = []
        self.controller.set_audit_sink(lambda e, r, m: events.append(e))
        self.controller.emergency_stop("x")
        with self.assertRaises(ControllerStoppedError):
            self.controller.start_run("Blocked")
        with self.assertRaises(ToolDeniedError):
            self.controller.authorize_tool("evil")
        self.controller.reset_stop(authorized=True)
        self.controller.start_run("Test")
        for _ in range(101):
            self.controller.consume_step("s")
        for expected in ("emergency_stop", "start_rejected", "tool_denied",
                         "recovery", "step_limit_reached"):
            self.assertIn(expected, events)

    # Regression of existing behavior
    def test_clamp_max_papers(self):
        self.assertEqual(self.controller.clamp_max_papers(None), 5)
        self.assertEqual(self.controller.clamp_max_papers(100), 10)
        self.assertEqual(self.controller.clamp_max_papers(0), 1)


class OrchestratorStage2Tests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.state_path = os.path.join(self.temp_dir, "stop.flag")
        self.db_path = os.path.join(self.temp_dir, "test_phase5_d.db")
        self._prev_env = os.environ.get("SCHOLARFLOW_STATE_PATH")
        os.environ["SCHOLARFLOW_STATE_PATH"] = self.state_path
        initialize_database(self.db_path)
        self.controller = SafetyController()
        self.orchestrator = ScholarOrchestrator(controller=self.controller, db_path=self.db_path)

    def tearDown(self):
        if self._prev_env is None:
            os.environ.pop("SCHOLARFLOW_STATE_PATH", None)
        else:
            os.environ["SCHOLARFLOW_STATE_PATH"] = self._prev_env
        for name in os.listdir(self.temp_dir):
            try:
                os.remove(os.path.join(self.temp_dir, name))
            except Exception:
                pass
        try:
            os.rmdir(self.temp_dir)
        except Exception:
            pass

    @staticmethod
    def _paper(arxiv_id, title):
        return ArxivPaperMetadata(
            arxiv_id=arxiv_id, title=title, authors="A", abstract="Abstract text",
            published_date="2026-01-01", updated_date="2026-01-01",
            categories="cs.AI", paper_url=f"http://x/{arxiv_id}", pdf_url=f"http://x/{arxiv_id}.pdf",
        )

    def _search_result(self, papers):
        return ArxivSearchResult(query="q", total_results_returned=len(papers), papers=papers)

    # Stop before a tool call prevents that call and discards results.
    def test_stop_prevents_subsequent_tools(self):
        def stop_then_result(*args, **kwargs):
            self.controller.emergency_stop("mid-run")
            return self._search_result([self._paper("s.1", "P1")])

        with patch("agent.orchestrator.search_arxiv", side_effect=stop_then_result) as m_search, \
             patch("agent.orchestrator.check_paper_duplicate") as m_dedup, \
             patch("agent.orchestrator.repo.insert_paper") as m_insert:
            metrics = self.orchestrator.run_discovery_workflow("q")

        m_search.assert_called_once()
        m_dedup.assert_not_called()
        m_insert.assert_not_called()
        self.assertEqual(metrics.status, AgentStatus.STOPPED)

    # Stop after tool return discards the result (no insert).
    def test_stop_after_tool_return_discards_result(self):
        with patch("agent.orchestrator.search_arxiv",
                   side_effect=lambda *a, **k: (self.controller.emergency_stop("x"),
                                                self._search_result([self._paper("s.2", "P2")]))[1]), \
             patch("agent.orchestrator.repo.insert_paper") as m_insert:
            metrics = self.orchestrator.run_discovery_workflow("q")
        m_insert.assert_not_called()
        self.assertEqual(metrics.status, AgentStatus.STOPPED)

    # Step limit prevents additional tools.
    def test_step_limit_prevents_additional_tools(self):
        self.controller.MAX_WORKFLOW_STEPS = 1
        with patch("agent.orchestrator.search_arxiv",
                   return_value=self._search_result([self._paper("s.3", "P3")])), \
             patch("agent.orchestrator.check_paper_duplicate") as m_dedup:
            metrics = self.orchestrator.run_discovery_workflow("q")
        m_dedup.assert_not_called()
        self.assertEqual(metrics.status, AgentStatus.LIMIT_REACHED)

    # Unauthorized tool cannot execute.
    def test_unauthorized_tool_cannot_execute(self):
        self.controller.ALLOWED_TOOLS = frozenset()
        with patch("agent.orchestrator.search_arxiv") as m_search:
            metrics = self.orchestrator.run_discovery_workflow("q")
        m_search.assert_not_called()
        self.assertEqual(metrics.status, AgentStatus.FAILED)

    # Paper cap prevents insert at the limit.
    def test_paper_limit_prevents_insert_at_cap(self):
        self.controller.SESSION_MAX_PAPERS = 1
        papers = [self._paper("s.4a", "A"), self._paper("s.4b", "B")]
        with patch("agent.orchestrator.search_arxiv", return_value=self._search_result(papers)), \
             patch("agent.orchestrator.check_paper_duplicate",
                   return_value=DedupResult(decision=DedupDecisionType.NEW, reason="")):
            metrics = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(metrics.status, AgentStatus.LIMIT_REACHED)
        self.assertEqual(metrics.papers_saved, 1)
        self.assertEqual(len(repo.list_papers(db_path=self.db_path)), 1)

    # Insert failure releases the reservation exactly once.
    def test_insert_failure_releases_reservation(self):
        self.controller.SESSION_MAX_PAPERS = 1
        with patch("agent.orchestrator.search_arxiv",
                   return_value=self._search_result([self._paper("s.5", "E")])), \
             patch("agent.orchestrator.check_paper_duplicate",
                   return_value=DedupResult(decision=DedupDecisionType.NEW, reason="")), \
             patch("agent.orchestrator.repo.insert_paper", side_effect=RuntimeError("db down")):
            metrics = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(metrics.status, AgentStatus.FAILED)
        self.assertEqual(self.controller.cumulative_papers_saved, 0)

    # Normal workflow completes.
    def test_normal_workflow_completes(self):
        with patch("agent.orchestrator.search_arxiv",
                   return_value=self._search_result([self._paper("s.6", "Good")])), \
             patch("agent.orchestrator.check_paper_duplicate",
                   return_value=DedupResult(decision=DedupDecisionType.NEW, reason="")):
            metrics = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(metrics.status, AgentStatus.COMPLETED)
        self.assertEqual(metrics.papers_saved, 1)

    # Regression: duplicates are skipped without aborting.
    def test_duplicate_skipped_regression(self):
        with patch("agent.orchestrator.search_arxiv",
                   return_value=self._search_result([self._paper("s.7", "Dup")])), \
             patch("agent.orchestrator.check_paper_duplicate",
                   return_value=DedupResult(decision=DedupDecisionType.DUPLICATE, reason="exists")):
            metrics = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(metrics.status, AgentStatus.COMPLETED)
        self.assertEqual(metrics.duplicates_skipped, 1)
        self.assertEqual(metrics.papers_saved, 0)

    # Regression: stopped start is rejected (fail closed) without calling tools.
    def test_start_rejected_when_stopped(self):
        self.controller.emergency_stop("pre")
        with patch("agent.orchestrator.search_arxiv") as m_search:
            metrics = self.orchestrator.run_discovery_workflow("q")
        m_search.assert_not_called()
        self.assertEqual(metrics.status, AgentStatus.STOPPED)


if __name__ == "__main__":
    unittest.main()