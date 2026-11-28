import os
import unittest
from unittest.mock import patch
from agent.orchestrator import ScholarOrchestrator
from agent.controller import SafetyController, AgentStatus
from tools.arxiv_tool import ArxivSearchResult, ArxivPaperMetadata
from tools.dedup_tool import DedupDecisionType, DedupResult
from tools.sanitizer_tool import SanitizationReport
from tools.analysis_tool import PaperAnalysisOutput
from tools.brief_tool import WeeklyBriefResult

class Phase5BTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Isolated Phase 5B test database (never touches Phase 5A's test_scholarflow.db)
        cls.db_path = os.path.abspath('test_phase5_b.db')
        if os.path.isfile(cls.db_path):
            os.remove(cls.db_path)
        from db.init_db import initialize_database
        initialize_database(custom_path=cls.db_path)
        cls.controller = SafetyController()
        cls.orchestrator = ScholarOrchestrator(controller=cls.controller, db_path=cls.db_path)

    @classmethod
    def tearDownClass(cls):
        # Safe teardown: remove only the Phase 5B database and its WAL sidecars
        for suffix in ('', '-wal', '-shm'):
            path = cls.db_path + suffix
            if os.path.isfile(path):
                os.remove(path)

    def test_full_workflow_with_mocks(self):
        # Pre‑populate DB with a paper to trigger duplicate detection
        import db.repository as repo
        existing_id = repo.insert_paper(
            title='Existing Paper',
            authors='Alice',
            abstract='Existing abstract',
            arxiv_id='dup.0001',
            source='arxiv',
            paper_url='http://arxiv.org/abs/dup.0001',
            pdf_url='http://arxiv.org/pdf/dup.0001.pdf',
            categories='cs.AI',
            db_path=self.db_path,
        )
        self.assertIsNotNone(existing_id)

        # Mock arXiv to return two papers: one duplicate, one new
        mock_arxiv_result = ArxivSearchResult(
            query='test',
            total_results_returned=2,
            papers=[
                # Duplicate paper (same arxiv_id)
                ArxivPaperMetadata(
                    arxiv_id='dup.0001',
                    title='Existing Paper',
                    authors='Alice',
                    abstract='Existing abstract',
                    published_date='2023-01-01',
                    updated_date='2023-01-02',
                    categories='cs.AI',
                    paper_url='http://arxiv.org/abs/dup.0001',
                    pdf_url='http://arxiv.org/pdf/dup.0001.pdf',
                ),
                # New paper
                ArxivPaperMetadata(
                    arxiv_id='new.0002',
                    title='New Paper',
                    authors='Bob',
                    abstract='New abstract',
                    published_date='2023-02-01',
                    updated_date='2023-02-02',
                    categories='cs.CL',
                    paper_url='http://arxiv.org/abs/new.0002',
                    pdf_url='http://arxiv.org/pdf/new.0002.pdf',
                ),
            ]
        )

        # Mock deduplication: first paper duplicate, second new
        def mock_check_duplicate(title, arxiv_id=None, db_path=None):
            if arxiv_id == 'dup.0001':
                return DedupResult(decision=DedupDecisionType.DUPLICATE, reason='arXiv ID exists')
            return DedupResult(decision=DedupDecisionType.NEW, reason='')

        # Mock sanitization (pass‑through)
        def mock_sanitize(raw_text):
            return SanitizationReport(
                is_safe=True,
                threats_detected=[],
                sanitized_text=raw_text,
                encapsulated_prompt_block=f"<paper_content>\n{raw_text}\n</paper_content>",
            )

        # Mock analysis tool (return dummy analysis)
        def mock_analyze(title, abstract, authors=None, categories=None,
                         model_name='gemini-1.5-flash', client=None):
            return PaperAnalysisOutput(
                summary='Summary',
                research_problem='Problem',
                methodology='Method',
                key_findings='Findings',
                limitations='Limitations',
                contributions='Contributions',
                relevance_explanation='Why relevant',
                model_name=model_name,
            )

        # Mock weekly brief generation
        def mock_generate_brief(week_start=None, week_end=None, persist=True, db_path=None):
            return WeeklyBriefResult(
                brief_id=None,
                week_start=week_start or '2023-01-01',
                week_end=week_end or '2023-01-07',
                content_markdown='Weekly brief content',
                papers_analyzed=1,
                is_sufficient_data=True,
                status_message='ok',
            )

        with patch('agent.orchestrator.search_arxiv', return_value=mock_arxiv_result), \
             patch('agent.orchestrator.check_paper_duplicate', side_effect=mock_check_duplicate), \
             patch('agent.orchestrator.sanitize_paper_content', side_effect=mock_sanitize), \
             patch('agent.orchestrator.analyze_paper_text', side_effect=mock_analyze), \
             patch('agent.orchestrator.generate_weekly_brief', side_effect=mock_generate_brief):
            # Run discovery
            disc_metrics = self.orchestrator.run_discovery_workflow(topic='test', categories=['cs.AI','cs.CL'], max_papers=5)
            self.assertEqual(disc_metrics.papers_fetched, 2)
            self.assertEqual(disc_metrics.papers_saved, 1)  # only new paper saved
            self.assertEqual(disc_metrics.duplicates_skipped, 1)
            # Run analysis on the newly saved paper (should be id+1)
            new_paper = repo.list_papers(search_query='New Paper', db_path=self.db_path)[0]
            analysis_metrics = self.orchestrator.run_analysis_workflow(paper_id=new_paper['id'], max_papers=5)
            self.assertEqual(analysis_metrics.analyses_completed, 1)
            # Run weekly brief workflow
            brief_metrics = self.orchestrator.run_weekly_brief_workflow()
            self.assertEqual(brief_metrics.status, AgentStatus.COMPLETED)

if __name__ == '__main__':
    unittest.main()