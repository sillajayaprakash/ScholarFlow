import os
import json
import unittest
from db import repository as repo
from agent.orchestrator import ScholarOrchestrator
from agent.controller import SafetyController

class Phase5ATests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Use test DB
        os.environ['DATABASE_PATH'] = 'test_scholarflow.db'
        # Ensure a fresh DB for each test run
        db_path = os.getenv('DATABASE_PATH')
        if os.path.isfile(db_path):
            os.remove(db_path)
        from db.init_db import initialize_database
        initialize_database()
        cls.controller = SafetyController()
        cls.orchestrator = ScholarOrchestrator(controller=cls.controller)

    def test_html_files_exist_and_include_app_js(self):
        web_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'web'))
        required_files = [
            'dashboard.html',
            'literature_watch.html',
            'research_library.html',
            'paper_details.html',
            'reading_planner.html',
            'weekly_brief.html',
            'agent_monitor.html',
        ]
        for fname in required_files:
            path = os.path.join(web_dir, fname)
            self.assertTrue(os.path.isfile(path), f"{fname} missing")
            with open(path, 'r', encoding='utf-8') as f:
                content = f.read()
                self.assertIn('<script src="/static/app.js"></script>', content,
                              f"{fname} does not include app.js script tag")

    def test_repository_basic_operations(self):
        # Insert a paper
        paper_id = repo.insert_paper(
            title='Test Paper',
            authors='Alice, Bob',
            abstract='An abstract.',
            arxiv_id='1234.5678',
            source='arxiv',
            paper_url='http://arxiv.org/abs/1234.5678',
            pdf_url='http://arxiv.org/pdf/1234.5678.pdf',
            categories='cs.AI',
        )
        self.assertIsNotNone(paper_id, "Paper insertion failed")
        # Duplicate arxiv_id should be ignored
        dup_id = repo.insert_paper(
            title='Duplicate',
            authors='Eve',
            abstract='Dup',
            arxiv_id='1234.5678',
            source='arxiv',
            paper_url='http://arxiv.org/abs/1234.5678',
            pdf_url='http://arxiv.org/pdf/1234.5678.pdf',
            categories='cs.AI',
        )
        self.assertIsNone(dup_id, "Duplicate paper was inserted")
        # Retrieve and update status
        paper = repo.get_paper_by_id(paper_id)
        self.assertEqual(paper['title'], 'Test Paper')
        updated = repo.update_paper_status(paper_id, 'reading')
        self.assertTrue(updated)
        paper2 = repo.get_paper_by_id(paper_id)
        self.assertEqual(paper2['status'], 'reading')

    def test_orchestrator_discovery_workflow_mock(self):
        # Mock arXiv tool to return a fixed paper list
        from unittest.mock import patch
        from tools.arxiv_tool import ArxivSearchResult, ArxivPaperMetadata
        mock_result = ArxivSearchResult(
            query='test',
            total_results_returned=1,
            papers=[ArxivPaperMetadata(
                arxiv_id='1111.2222',
                title='Mock Paper',
                authors='John Doe',
                abstract='Mock abstract.',
                published_date='2023-01-01',
                updated_date='2023-01-02',
                categories='cs.AI',
                paper_url='http://arxiv.org/abs/1111.2222',
                pdf_url='http://arxiv.org/pdf/1111.2222.pdf',
            )]
        )
        with patch('agent.orchestrator.search_arxiv', return_value=mock_result):
            metrics = self.orchestrator.run_discovery_workflow(topic='test', categories=['cs.AI'], max_papers=2)
            self.assertEqual(metrics.papers_fetched, 1)
            self.assertEqual(metrics.papers_saved, 1)

if __name__ == '__main__':
    unittest.main()
