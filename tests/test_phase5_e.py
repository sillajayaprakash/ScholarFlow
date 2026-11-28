"""Phase 5E — Failure injection against the EXISTING implementation.

No implementation fixes. All external calls mocked (except the real arXiv parser,
which is exercised with a mocked HTTP session). Isolated temp DB + temp stop-state
path. No production DB/stop-state access.
"""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from agent.controller import AgentStatus, SafetyController
from agent.orchestrator import ScholarOrchestrator
from db.init_db import initialize_database
import db.repository as repo
from tools.arxiv_tool import ArxivSearchResult, ArxivPaperMetadata
from tools.dedup_tool import DedupDecisionType, DedupResult
from tools.brief_tool import WeeklyBriefResult


def _paper(arxiv_id, title):
    return ArxivPaperMetadata(
        arxiv_id=arxiv_id, title=title, authors="A", abstract="Abstract text",
        published_date="2026-01-01", updated_date="2026-01-01",
        categories="cs.AI", paper_url=f"http://x/{arxiv_id}", pdf_url=f"http://x/{arxiv_id}.pdf",
    )


def _search(papers):
    return ArxivSearchResult(query="q", total_results_returned=len(papers), papers=papers)


def _brief(sufficient=True):
    return WeeklyBriefResult(
        brief_id=None, week_start="2026-01-01", week_end="2026-01-07",
        content_markdown="md", papers_analyzed=1,
        is_sufficient_data=sufficient, status_message="ok",
    )


def _client_json(text):
    client = MagicMock()
    resp = MagicMock()
    resp.text = text
    client.models.generate_content.return_value = resp
    return client


_JSON_OK = json.dumps({
    "summary": "s", "research_problem": "p", "methodology": "m",
    "key_findings": "k", "limitations": "l", "contributions": "c",
    "relevance_explanation": "r"})


class _FakeResponse:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        return None


class _FakeSession:
    """Mocked requests.Session returning a fixed body (no network)."""

    def __init__(self, text):
        self._text = text

    def get(self, *args, **kwargs):
        return _FakeResponse(self._text)


class Phase5EFailureTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.state_path = os.path.join(self.temp_dir, "stop.flag")
        self.db_path = os.path.join(self.temp_dir, "test_phase5_e.db")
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

    def _insert_paper(self, arxiv_id="e.1", title="Paper"):
        return repo.insert_paper(title=title, authors="A", abstract="Abstract text",
                                 arxiv_id=arxiv_id, db_path=self.db_path)

    def _errors_logged(self, run_id):
        logs = repo.list_agent_logs(run_id=run_id, db_path=self.db_path)
        return any(log.get("status") == "error" for log in logs)

    # 1. arXiv network failure
    def test_search_network_failure_failed(self):
        with patch("agent.orchestrator.search_arxiv",
                   return_value=ArxivSearchResult(query="q", total_results_returned=0,
                                                  papers=[], error_message="network timeout")):
            m = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(m.status, AgentStatus.FAILED)
        self.assertEqual(m.papers_saved, 0)
        self.assertTrue(self._errors_logged(m.run_id))

    # 2a. Real arXiv parser with malformed XML (network mocked via fake session)
    def test_search_malformed_xml_returns_error(self):
        session = _FakeSession("<feed><entry>malformed")
        m = self.orchestrator.run_discovery_workflow("q", session=session)
        self.assertEqual(m.status, AgentStatus.FAILED)
        self.assertEqual(m.papers_saved, 0)

    # 2b. Orchestrator resilience to an unexpected search exception
    def test_search_unexpected_exception_failed(self):
        with patch("agent.orchestrator.search_arxiv", side_effect=ValueError("boom")):
            m = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(m.status, AgentStatus.FAILED)
        self.assertTrue(self._errors_logged(m.run_id))

    # 3. Empty search response
    def test_search_empty_completes_zero(self):
        with patch("agent.orchestrator.search_arxiv", return_value=_search([])):
            m = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(m.status, AgentStatus.COMPLETED)
        self.assertEqual(m.papers_fetched, 0)
        self.assertEqual(m.papers_saved, 0)
        self.assertEqual(repo.list_papers(db_path=self.db_path), [])

    # 4. Gemini timeout then successful retry (real retry loop)
    def test_gemini_timeout_then_success(self):
        pid = self._insert_paper()
        good = _client_json(_JSON_OK)
        good.models.generate_content.side_effect = [TimeoutError("t"), good.models.generate_content.return_value]
        m = self.orchestrator.run_analysis_workflow(paper_id=pid, client=good)
        self.assertEqual(m.analyses_completed, 1)
        self.assertEqual(good.models.generate_content.call_count, 2)
        self.assertIsNotNone(repo.get_analysis_by_paper_id(pid, db_path=self.db_path))

    # 5. Gemini invalid JSON: exact retry count + no analysis persisted
    def test_gemini_invalid_json_isolated(self):
        pid = self._insert_paper()
        bad = _client_json("not json")
        m = self.orchestrator.run_analysis_workflow(paper_id=pid, client=bad)
        self.assertEqual(m.analyses_completed, 0)
        self.assertEqual(bad.models.generate_content.call_count, 2)
        self.assertIsNone(repo.get_analysis_by_paper_id(pid, db_path=self.db_path))
        self.assertEqual(repo.get_paper_by_id(pid, db_path=self.db_path)["status"], "unread")
        self.assertTrue(self._errors_logged(m.run_id))

    # 6. Gemini persistent failure: exact retry count + final failure behavior
    def test_gemini_persistent_failure_isolated(self):
        pid = self._insert_paper()
        client = MagicMock()
        client.models.generate_content.side_effect = [TimeoutError("a"), TimeoutError("b")]
        m = self.orchestrator.run_analysis_workflow(paper_id=pid, client=client)
        self.assertEqual(m.analyses_completed, 0)
        self.assertEqual(client.models.generate_content.call_count, 2)
        self.assertIsNone(repo.get_analysis_by_paper_id(pid, db_path=self.db_path))
        self.assertEqual(repo.get_paper_by_id(pid, db_path=self.db_path)["status"], "unread")
        self.assertTrue(self._errors_logged(m.run_id))

    # 7. Sanitizer failure: paper stays unanalyzed, no analysis persisted
    def test_sanitizer_failure_isolated(self):
        pid = self._insert_paper()
        with patch("agent.orchestrator.sanitize_paper_content", side_effect=RuntimeError("sanitizer down")):
            m = self.orchestrator.run_analysis_workflow(paper_id=pid, client=MagicMock())
        self.assertEqual(m.analyses_completed, 0)
        self.assertIsNone(repo.get_analysis_by_paper_id(pid, db_path=self.db_path))
        self.assertEqual(repo.get_paper_by_id(pid, db_path=self.db_path)["status"], "unread")
        self.assertTrue(self._errors_logged(m.run_id))

    # 8. DB insert failure during discovery
    def test_db_insert_failure_discovery_failed(self):
        with patch("agent.orchestrator.search_arxiv",
                   return_value=_search([_paper("e.8", "P")])), \
             patch("agent.orchestrator.check_paper_duplicate",
                   return_value=DedupResult(decision=DedupDecisionType.NEW, reason="")), \
             patch("agent.orchestrator.repo.insert_paper", side_effect=RuntimeError("db down")):
            m = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(m.status, AgentStatus.FAILED)
        self.assertEqual(self.controller.cumulative_papers_saved, 0)
        self.assertEqual(repo.list_papers(db_path=self.db_path), [])
        self.assertTrue(self._errors_logged(m.run_id))

    # 9. DB insert failure during analysis: no analysis row, status not analyzed
    def test_db_insert_failure_analysis_isolated(self):
        pid = self._insert_paper()
        good = _client_json(_JSON_OK)
        with patch("agent.orchestrator.repo.insert_analysis", side_effect=RuntimeError("db down")):
            m = self.orchestrator.run_analysis_workflow(paper_id=pid, client=good)
        self.assertEqual(m.analyses_completed, 0)
        self.assertIsNone(repo.get_analysis_by_paper_id(pid, db_path=self.db_path))
        self.assertNotEqual(repo.get_paper_by_id(pid, db_path=self.db_path)["status"], "analyzed")
        self.assertTrue(self._errors_logged(m.run_id))

    # 10. DB read failure
    def test_db_read_failure_failed(self):
        with patch("agent.orchestrator.repo.get_paper_by_id", side_effect=RuntimeError("read down")):
            m = self.orchestrator.run_analysis_workflow(paper_id=1)
        self.assertEqual(m.status, AgentStatus.FAILED)
        self.assertTrue(self._errors_logged(m.run_id))

    # 11. Brief generation failure
    def test_brief_generation_failure_failed(self):
        with patch("agent.orchestrator.generate_weekly_brief", side_effect=RuntimeError("brief down")):
            m = self.orchestrator.run_weekly_brief_workflow()
        self.assertEqual(m.status, AgentStatus.FAILED)
        self.assertTrue(self._errors_logged(m.run_id))

    # 12. Insufficient data for brief
    def test_brief_insufficient_data_completed(self):
        with patch("agent.orchestrator.generate_weekly_brief", return_value=_brief(sufficient=False)):
            m = self.orchestrator.run_weekly_brief_workflow()
        self.assertEqual(m.status, AgentStatus.COMPLETED)

    # 13. Mid-workflow partial save with REAL first insert, failed second
    def test_failure_partway_partial_saved(self):
        real_insert = repo.insert_paper
        calls = {"n": 0}

        def flaky(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                return real_insert(*args, **kwargs)
            raise RuntimeError("db down")

        papers = [_paper("e.13a", "A"), _paper("e.13b", "B")]
        with patch("agent.orchestrator.search_arxiv", return_value=_search(papers)), \
             patch("agent.orchestrator.check_paper_duplicate",
                   return_value=DedupResult(decision=DedupDecisionType.NEW, reason="")), \
             patch("agent.orchestrator.repo.insert_paper", side_effect=flaky):
            m = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(m.status, AgentStatus.FAILED)
        self.assertEqual(m.papers_saved, 1)
        self.assertEqual(self.controller.cumulative_papers_saved, 1)
        stored = repo.list_papers(db_path=self.db_path)
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["arxiv_id"], "e.13a")
        self.assertTrue(self._errors_logged(m.run_id))

    # 14. Recovery after failure + dedup on the subsequent identical run
    def test_recovery_after_failure_succeeds(self):
        with patch("agent.orchestrator.search_arxiv",
                   return_value=ArxivSearchResult(query="q", total_results_returned=0,
                                                  papers=[], error_message="down")):
            first = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(first.status, AgentStatus.FAILED)

        with patch("agent.orchestrator.search_arxiv",
                   return_value=_search([_paper("e.14", "Recovered")])), \
             patch("agent.orchestrator.check_paper_duplicate",
                   return_value=DedupResult(decision=DedupDecisionType.NEW, reason="")):
            second = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(second.status, AgentStatus.COMPLETED)
        self.assertEqual(second.papers_saved, 1)
        self.assertEqual(len(repo.list_papers(db_path=self.db_path)), 1)

        # Identical third run uses the REAL dedup check -> duplicate, no new row.
        with patch("agent.orchestrator.search_arxiv",
                   return_value=_search([_paper("e.14", "Recovered")])):
            third = self.orchestrator.run_discovery_workflow("q")
        self.assertEqual(third.status, AgentStatus.COMPLETED)
        self.assertEqual(third.papers_saved, 0)
        self.assertEqual(len(repo.list_papers(db_path=self.db_path)), 1)

    # 15. Partial success: persisted success, absent failure, correct metrics
    def test_partial_success_status_and_logs(self):
        p1 = self._insert_paper("e.15a", "A")
        p2 = self._insert_paper("e.15b", "B")
        good = _client_json(_JSON_OK)
        good.models.generate_content.side_effect = [
            good.models.generate_content.return_value, TimeoutError("x"), TimeoutError("y")]
        m = self.orchestrator.run_analysis_workflow(max_papers=5, client=good)
        self.assertEqual(m.analyses_completed, 1)
        self.assertEqual(m.status, AgentStatus.COMPLETED)
        self.assertTrue(m.errors_encountered)
        a1 = repo.get_analysis_by_paper_id(p1, db_path=self.db_path)
        a2 = repo.get_analysis_by_paper_id(p2, db_path=self.db_path)
        self.assertEqual((a1 is not None) + (a2 is not None), 1)
        self.assertTrue(self._errors_logged(m.run_id))

    # 16. Emergency stop not bypassed during failures
    def test_emergency_stop_not_bypassed_on_failure(self):
        def stop_then_error(*a, **k):
            self.controller.emergency_stop("mid")
            return ArxivSearchResult(query="q", total_results_returned=0, papers=[], error_message="x")
        with patch("agent.orchestrator.search_arxiv", side_effect=stop_then_error), \
             patch("agent.orchestrator.repo.insert_paper") as m_insert:
            m = self.orchestrator.run_discovery_workflow("q")
        m_insert.assert_not_called()
        self.assertEqual(m.status, AgentStatus.STOPPED)


if __name__ == "__main__":
    unittest.main()