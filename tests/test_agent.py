"""Comprehensive verification test suite for ScholarFlow Phase 3.

Tests:
1. Successful discovery workflow (arXiv query -> dedup -> insert into SQLite -> activity logs).
2. Duplicate papers are skipped and counted accurately in metrics.
3. Uncertain duplicates are flagged for manual review without aborting the loop.
4. Maximum paper limit is strictly enforced (clamped to max 10).
5. Emergency stop / StopToken works responsively.
6. Cancellation is verified between workflow steps.
7. Analysis workflow success (sanitization -> Gemini analysis -> save to SQLite).
8. Analysis failure on a single paper is isolated without crashing the entire run.
9. Weekly brief workflow execution and persistence.
10. Unexpected exceptions are caught gracefully and logged.
11. Concurrent workflow runs are prevented (single-run lock).
12. All workflow actions and errors are persisted to the agent_logs table.
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from agent.controller import SafetyController, StopToken, AgentStatus, RunMetrics
from agent.orchestrator import ScholarOrchestrator
from db.init_db import initialize_database
import db.repository as repo
from tools.arxiv_tool import ArxivSearchResult, ArxivPaperMetadata
from tools.analysis_tool import PaperAnalysisOutput


def create_mock_arxiv_paper(arxiv_id: str, title: str, abstract: str = "Test abstract") -> ArxivPaperMetadata:
    return ArxivPaperMetadata(
        arxiv_id=arxiv_id,
        title=title,
        authors="Test Author",
        abstract=abstract,
        published_date="2026-11-20",
        updated_date="2026-11-20",
        categories="cs.AI",
        paper_url=f"http://arxiv.org/abs/{arxiv_id}",
        pdf_url=f"http://arxiv.org/pdf/{arxiv_id}.pdf",
    )


class TestScholarFlowAgent(unittest.TestCase):
    def setUp(self):
        # Create an isolated temporary SQLite database for each test
        self.temp_dir = tempfile.mkdtemp()
        self.test_db = os.path.join(self.temp_dir, "test_agent.db")
        # Isolate persistent stop state so emergency-stop tests cannot leak across tests
        self._prev_state_path = os.environ.get("SCHOLARFLOW_STATE_PATH")
        os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(self.temp_dir, "stop.flag")
        initialize_database(self.test_db)
        self.controller = SafetyController()
        self.orchestrator = ScholarOrchestrator(controller=self.controller, db_path=self.test_db)

    def tearDown(self):
        if self._prev_state_path is None:
            os.environ.pop("SCHOLARFLOW_STATE_PATH", None)
        else:
            os.environ["SCHOLARFLOW_STATE_PATH"] = self._prev_state_path
        if os.path.exists(self.test_db):
            try:
                os.remove(self.test_db)
            except Exception:
                pass
        try:
            os.rmdir(self.temp_dir)
        except Exception:
            pass

    # =========================================================================
    # 1. DISCOVERY WORKFLOW TESTS
    # =========================================================================
    @patch("agent.orchestrator.search_arxiv")
    def test_successful_discovery_workflow(self, mock_search):
        # Mock arXiv returning 2 papers
        p1 = create_mock_arxiv_paper("2310.00001", "Paper One on Autonomous Agents")
        p2 = create_mock_arxiv_paper("2310.00002", "Paper Two on LLM Reasoning")
        mock_search.return_value = ArxivSearchResult(
            query="Agents",
            total_results_returned=2,
            papers=[p1, p2],
        )

        metrics = self.orchestrator.run_discovery_workflow(topic="Agents", max_papers=5)

        self.assertEqual(metrics.status, AgentStatus.COMPLETED)
        self.assertEqual(metrics.papers_fetched, 2)
        self.assertEqual(metrics.papers_saved, 2)
        self.assertEqual(metrics.duplicates_skipped, 0)

        # Verify database has both papers
        papers = repo.list_papers(db_path=self.test_db)
        self.assertEqual(len(papers), 2)

        # Verify agent_logs recorded activities
        logs = repo.list_agent_logs(run_id=metrics.run_id, db_path=self.test_db)
        self.assertGreater(len(logs), 0)

    @patch("agent.orchestrator.search_arxiv")
    def test_discovery_skips_duplicates(self, mock_search):
        # Insert existing paper into database first
        repo.insert_paper(
            title="Existing Pre-print",
            authors="Author",
            abstract="Abstract",
            arxiv_id="2310.00001",
            db_path=self.test_db,
        )

        # Mock arXiv returning duplicate paper + 1 new paper
        p1 = create_mock_arxiv_paper("2310.00001", "Existing Pre-print")  # Duplicate
        p2 = create_mock_arxiv_paper("2310.00003", "Brand New Discovery") # New
        mock_search.return_value = ArxivSearchResult(
            query="AI",
            total_results_returned=2,
            papers=[p1, p2],
        )

        metrics = self.orchestrator.run_discovery_workflow(topic="AI", max_papers=5)

        self.assertEqual(metrics.status, AgentStatus.COMPLETED)
        self.assertEqual(metrics.papers_saved, 1)
        self.assertEqual(metrics.duplicates_skipped, 1)

    @patch("agent.orchestrator.search_arxiv")
    def test_discovery_uncertain_duplicate_handling(self, mock_search):
        # Insert existing paper
        repo.insert_paper(
            title="Multi-Agent Systems for Robotic Swarm Coordination",
            authors="Author",
            abstract="Abstract",
            arxiv_id="2310.00010",
            db_path=self.test_db,
        )

        # Mock arXiv paper with rephrased title to trigger UNCERTAIN match (ratio ~0.80, between 0.75 and 0.88)
        p_uncertain = create_mock_arxiv_paper("2310.99999", "Multi-Agent Systems for Swarm Coordination in Robotics")
        mock_search.return_value = ArxivSearchResult(
            query="Swarm",
            total_results_returned=1,
            papers=[p_uncertain],
        )

        metrics = self.orchestrator.run_discovery_workflow(topic="Swarm", max_papers=5)

        self.assertEqual(metrics.status, AgentStatus.COMPLETED)
        self.assertEqual(metrics.uncertain_flagged, 1)
        # Uncertain papers are saved for review rather than dropped silently
        self.assertEqual(metrics.papers_saved, 1)

    @patch("agent.orchestrator.search_arxiv")
    def test_paper_limit_enforced(self, mock_search):
        mock_search.return_value = ArxivSearchResult(
            query="Limit",
            total_results_returned=0,
            papers=[],
        )

        # Request 100 papers, orchestrator must clamp to ABSOLUTE_MAX_PAPERS (10)
        self.orchestrator.run_discovery_workflow(topic="Limit", max_papers=100)
        called_max = mock_search.call_args[1]["max_results"]
        self.assertEqual(called_max, 10)

    # =========================================================================
    # 2. EMERGENCY STOP & CANCELLATION TESTS
    # =========================================================================
    @patch("agent.orchestrator.search_arxiv")
    def test_emergency_stop_responsive(self, mock_search):
        # Set stop token before execution
        self.controller.emergency_stop("Simulated kill switch trigger")

        metrics = self.orchestrator.run_discovery_workflow(topic="Kill Switch Test")

        self.assertEqual(metrics.status, AgentStatus.STOPPED)
        mock_search.assert_not_called()  # Did not invoke network call

    @patch("agent.orchestrator.search_arxiv")
    def test_cancellation_checked_between_steps(self, mock_search):
        p1 = create_mock_arxiv_paper("2310.001", "Paper 1")
        p2 = create_mock_arxiv_paper("2310.002", "Paper 2")
        p3 = create_mock_arxiv_paper("2310.003", "Paper 3")
        mock_search.return_value = ArxivSearchResult(
            query="Test",
            total_results_returned=3,
            papers=[p1, p2, p3],
        )

        # Patch check_paper_duplicate to trigger stop during first paper processing
        original_check = repo.get_paper_by_arxiv_id
        def trigger_stop_on_first(arxiv_id, db_path=None):
            self.controller.emergency_stop("Stop mid-iteration")
            return original_check(arxiv_id, db_path=db_path)

        with patch("agent.orchestrator.repo.get_paper_by_arxiv_id", side_effect=trigger_stop_on_first):
            metrics = self.orchestrator.run_discovery_workflow(topic="Mid-loop test", max_papers=3)

        self.assertEqual(metrics.status, AgentStatus.STOPPED)
        # Should have stopped early
        papers = repo.list_papers(db_path=self.test_db)
        self.assertLessEqual(len(papers), 1)

    # =========================================================================
    # 3. ANALYSIS WORKFLOW TESTS
    # =========================================================================
    @patch("agent.orchestrator.analyze_paper_text")
    def test_analysis_workflow_success(self, mock_analyze):
        # Insert 1 unanalyzed paper
        p_id = repo.insert_paper(
            title="Reasoning with Thought Models",
            authors="Researcher",
            abstract="Presents chain-of-thought methods.",
            arxiv_id="2310.0050",
            db_path=self.test_db,
        )

        mock_analyze.return_value = PaperAnalysisOutput(
            summary="Breakdown of reasoning models.",
            research_problem="Arithmetic failure modes.",
            methodology="Step-by-step reasoning prompts.",
            key_findings="Accuracy boosted by 20%.",
            limitations="High inference latency.",
            contributions="Benchmark and framework.",
            relevance_explanation="Actionable for agent tasks.",
            model_name="gemini-2.5-flash",
        )

        metrics = self.orchestrator.run_analysis_workflow(paper_id=p_id)

        self.assertEqual(metrics.status, AgentStatus.COMPLETED)
        self.assertEqual(metrics.analyses_completed, 1)

        # Verify analysis in SQLite
        saved_analysis = repo.get_analysis_by_paper_id(p_id, db_path=self.test_db)
        self.assertIsNotNone(saved_analysis)
        self.assertEqual(saved_analysis["summary"], "Breakdown of reasoning models.")

    @patch("agent.orchestrator.analyze_paper_text")
    def test_single_paper_analysis_failure_does_not_crash_run(self, mock_analyze):
        # Insert 2 unanalyzed papers
        p1_id = repo.insert_paper(
            title="Failing Paper",
            authors="A",
            abstract="Malformed abstract",
            arxiv_id="2310.0061",
            db_path=self.test_db,
        )
        p2_id = repo.insert_paper(
            title="Succeeding Paper",
            authors="B",
            abstract="Good abstract",
            arxiv_id="2310.0062",
            db_path=self.test_db,
        )

        # Mock first call failing, second succeeding
        mock_analyze.side_effect = [
            RuntimeError("Gemini quota exceeded on paper 1"),
            PaperAnalysisOutput(
                summary="Success on paper 2.",
                research_problem="Problem 2.",
                methodology="Method 2.",
                key_findings="Findings 2.",
                limitations="Limitations 2.",
                contributions="Contributions 2.",
                relevance_explanation="Relevance 2.",
                model_name="gemini-2.5-flash",
            )
        ]

        metrics = self.orchestrator.run_analysis_workflow(max_papers=5)

        self.assertEqual(metrics.status, AgentStatus.COMPLETED)
        self.assertEqual(metrics.analyses_completed, 1)
        self.assertEqual(len(metrics.errors_encountered), 1)
        self.assertIn("Failing Paper", metrics.errors_encountered[0])

        # Verify paper 2 has analysis saved
        self.assertIsNone(repo.get_analysis_by_paper_id(p1_id, db_path=self.test_db))
        self.assertIsNotNone(repo.get_analysis_by_paper_id(p2_id, db_path=self.test_db))

    # =========================================================================
    # 4. WEEKLY BRIEF WORKFLOW TESTS
    # =========================================================================
    def test_weekly_brief_workflow(self):
        # Add paper and analysis
        p_id = repo.insert_paper(
            title="Weekly Digest Test Paper",
            authors="Author",
            abstract="Abstract",
            arxiv_id="2310.0070",
            categories="cs.AI",
            db_path=self.test_db,
        )
        repo.insert_analysis(
            paper_id=p_id,
            summary="Summary",
            methodology="Method",
            key_findings="Findings",
            limitations="Limitations",
            model_name="gemini-2.5-flash",
            db_path=self.test_db,
        )

        metrics = self.orchestrator.run_weekly_brief_workflow()

        self.assertEqual(metrics.status, AgentStatus.COMPLETED)
        briefs = repo.list_weekly_briefs(db_path=self.test_db)
        self.assertEqual(len(briefs), 1)

    # =========================================================================
    # 5. CONCURRENCY & EXCEPTION HANDLING TESTS
    # =========================================================================
    def test_concurrent_runs_prevented(self):
        # Simulate active run
        self.controller.start_run("Manual Run")
        self.assertTrue(self.controller.is_busy())

        with self.assertRaises(RuntimeError) as ctx:
            self.orchestrator.run_discovery_workflow(topic="Blocked")
        self.assertIn("is currently running", str(ctx.exception))

    def test_unexpected_exceptions_captured_in_logs(self):
        with patch("agent.orchestrator.search_arxiv", side_effect=Exception("Critical system failure")):
            metrics = self.orchestrator.run_discovery_workflow(topic="Crash test")

        self.assertEqual(metrics.status, AgentStatus.FAILED)
        self.assertIn("Critical system failure", metrics.errors_encountered[0])

        # Verify error recorded in agent_logs
        logs = repo.list_agent_logs(run_id=metrics.run_id, db_path=self.test_db)
        error_logs = [log for log in logs if log["status"] == "error"]
        self.assertGreater(len(error_logs), 0)


if __name__ == "__main__":
    unittest.main()
