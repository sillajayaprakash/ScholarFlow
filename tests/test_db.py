
"""Standalone verification test suite for ScholarFlow database layer.

Runs automated tests against a temporary test SQLite database to verify:
1. Database initialization and table creation
2. Paper insertion and unique arXiv ID duplicate prevention
3. Title-based duplicate detection
4. Paper retrieval, updates (status, favorite, relevance score), and listing
5. Foreign key enforcement (analyses & reading_plans linked to papers)
6. Cascade deletion behavior
7. Analysis insertion and retrieval
8. Reading plan creation, listing with paper joins, and completion updates
9. Weekly brief insertion and retrieval
10. Agent log recording and filtering
11. Transaction rollback behavior on simulated failure
"""

import os
import sqlite3
import tempfile
import sys
import unittest

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from db.init_db import initialize_database
from db.connection import get_db_context
import db.repository as repo


class DatabaseTests(unittest.TestCase):
    """Database-layer verification using isolated temporary databases.

    Every test receives a freshly initialized temporary database. Temporary
    files are removed in tearDown, so the production database is never
    touched.
    """

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="scholarflow_test_db_")
        self.db_path = os.path.join(self.temp_dir, "test_scholarflow.db")
        initialize_database(self.db_path)

    def tearDown(self):
        if os.path.exists(self.db_path):
            try:
                os.remove(self.db_path)
            except OSError:
                pass
        try:
            os.rmdir(self.temp_dir)
        except OSError:
            pass

    def test_database_initialization_and_tables(self):
        # 1. Initialize Database
        self.assertTrue(os.path.exists(self.db_path), "Database file was not created!")

        # Verify tables created
        with get_db_context(self.db_path) as conn:
            cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table';")
            tables = {row["name"] for row in cursor.fetchall()}
        expected_tables = {"papers", "analyses", "reading_plans", "weekly_briefs", "agent_logs"}
        self.assertTrue(
            expected_tables.issubset(tables), f"Missing tables! Found: {tables}"
        )

    def test_paper_insertion_and_retrieval(self):
        # 2. Paper Insertion & Retrieval
        paper1_id = repo.insert_paper(
            title="Attention Is All You Need",
            authors="Vaswani et al.",
            abstract="The dominant sequence transduction models are based on complex recurrent or convolutional neural networks...",
            arxiv_id="1706.03762",
            published_date="2017-06-12",
            categories="cs.CL, cs.AI",
            pdf_url="https://arxiv.org/pdf/1706.03762.pdf",
            db_path=self.db_path,
        )
        self.assertIsNotNone(paper1_id)
        self.assertGreater(paper1_id, 0, "Failed to insert paper1!")

        fetched_p1 = repo.get_paper_by_id(paper1_id, db_path=self.db_path)
        self.assertIsNotNone(fetched_p1, "Failed to fetch paper by ID!")
        self.assertEqual(fetched_p1["title"], "Attention Is All You Need")
        self.assertEqual(fetched_p1["arxiv_id"], "1706.03762")
        self.assertEqual(fetched_p1["status"], "unread")
        self.assertEqual(fetched_p1["is_favorite"], 0)

    def test_duplicate_arxiv_id_prevention(self):
        # 3. Duplicate arXiv ID Prevention
        repo.insert_paper(
            title="Attention Is All You Need",
            authors="Vaswani et al.",
            abstract="Different abstract...",
            arxiv_id="1706.03762",
            db_path=self.db_path,
        )
        dup_paper_id = repo.insert_paper(
            title="Attention Is All You Need (Duplicate Attempt)",
            authors="Different Author",
            abstract="Different abstract...",
            arxiv_id="1706.03762",  # Same arXiv ID
            db_path=self.db_path,
        )
        self.assertIsNone(
            dup_paper_id, "Duplicate paper with same arXiv ID was mistakenly inserted!"
        )
        self.assertTrue(repo.paper_exists_by_arxiv_id("1706.03762", db_path=self.db_path))

    def test_title_based_duplicate_check(self):
        # 4. Title-based Duplicate Check
        repo.insert_paper(
            title="Attention Is All You Need",
            authors="Vaswani et al.",
            abstract="Abstract...",
            arxiv_id="1706.03762",
            db_path=self.db_path,
        )
        self.assertTrue(
            repo.paper_exists_by_title("attention is all you need", db_path=self.db_path)
        )
        self.assertFalse(
            repo.paper_exists_by_title("Non-Existent Paper Title", db_path=self.db_path)
        )

    def test_paper_updates(self):
        # 5. Paper Updates (Status, Favorite, Relevance Score)
        paper1_id = repo.insert_paper(
            title="Attention Is All You Need",
            authors="Vaswani et al.",
            abstract="Abstract...",
            arxiv_id="1706.03762",
            db_path=self.db_path,
        )
        status_updated = repo.update_paper_status(paper1_id, "reading", db_path=self.db_path)
        fav_updated = repo.toggle_paper_favorite(paper1_id, True, db_path=self.db_path)
        score_updated = repo.update_paper_relevance_score(paper1_id, 4.8, db_path=self.db_path)
        self.assertTrue(status_updated and fav_updated and score_updated, "Update operations failed!")

        updated_p1 = repo.get_paper_by_id(paper1_id, db_path=self.db_path)
        self.assertEqual(updated_p1["status"], "reading")
        self.assertEqual(updated_p1["is_favorite"], 1)
        self.assertEqual(updated_p1["relevance_score"], 4.8)

    def test_ai_analysis_insertion_and_retrieval(self):
        # 6. AI Analysis Insertion & Retrieval
        paper1_id = repo.insert_paper(
            title="Attention Is All You Need",
            authors="Vaswani et al.",
            abstract="Abstract...",
            arxiv_id="1706.03762",
            db_path=self.db_path,
        )
        analysis_id = repo.insert_analysis(
            paper_id=paper1_id,
            summary="Introduced Transformer architecture based solely on self-attention mechanisms.",
            research_problem="Recurrent networks prevent parallelization across sequence lengths.",
            methodology="Multi-Head Self-Attention layers combined with feed-forward sublayers.",
            key_findings="Superior BLEU score on WMT 2014 English-to-German with reduced training time.",
            limitations="Quadratic computational complexity with respect to sequence length.",
            contributions="Dispensed with recurrence and convolutions entirely.",
            relevance_explanation="Seminal foundation for all modern LLMs.",
            model_name="gemini-2.5-flash",
            db_path=self.db_path,
        )
        self.assertGreater(analysis_id, 0, "Failed to insert analysis!")
        fetched_analysis = repo.get_analysis_by_paper_id(paper1_id, db_path=self.db_path)
        self.assertIsNotNone(fetched_analysis, "Failed to retrieve analysis!")
        self.assertEqual(fetched_analysis["model_name"], "gemini-2.5-flash")

        # Verify paper status automatically transitioned to 'analyzed'
        paper_after_analysis = repo.get_paper_by_id(paper1_id, db_path=self.db_path)
        self.assertEqual(paper_after_analysis["status"], "analyzed")

    def test_reading_plan_crud(self):
        # 7. Reading Plan Creation & Progress Update
        paper1_id = repo.insert_paper(
            title="Attention Is All You Need",
            authors="Vaswani et al.",
            abstract="Abstract...",
            arxiv_id="1706.03762",
            db_path=self.db_path,
        )
        plan_id = repo.create_reading_plan(
            paper_id=paper1_id,
            scheduled_date="2026-12-01",
            priority="high",
            estimated_minutes=45,
            notes="Focus specifically on section 3.2 multi-head attention.",
            db_path=self.db_path,
        )
        self.assertGreater(plan_id, 0, "Failed to create reading plan!")

        plans = repo.list_reading_plans(status="pending", db_path=self.db_path)
        self.assertEqual(len(plans), 1, f"Expected 1 plan, found {len(plans)}")
        self.assertEqual(plans[0]["title"], "Attention Is All You Need")
        self.assertEqual(plans[0]["priority"], "high")

        # Update plan to completed
        repo.update_reading_plan_status(plan_id, "completed", progress_percent=100, db_path=self.db_path)
        completed_plans = repo.list_reading_plans(status="completed", db_path=self.db_path)
        self.assertEqual(len(completed_plans), 1)
        self.assertIsNotNone(completed_plans[0]["completed_at"])

    def test_weekly_brief_insertion_and_retrieval(self):
        # 8. Weekly Brief Insertion & Retrieval
        brief_id = repo.insert_weekly_brief(
            week_start="2026-11-20",
            week_end="2026-11-27",
            content="# Weekly Research Brief\n\nAnalyzed groundbreaking attention mechanisms.",
            papers_analyzed=1,
            db_path=self.db_path,
        )
        self.assertGreater(brief_id, 0, "Failed to insert weekly brief!")
        briefs = repo.list_weekly_briefs(db_path=self.db_path)
        self.assertEqual(len(briefs), 1)
        self.assertEqual(briefs[0]["papers_analyzed"], 1)

    def test_agent_logs_insertion_and_filtering(self):
        # 9. Agent Logs Insertion & Filtering
        log_id1 = repo.insert_agent_log(
            run_id="run_001",
            event_type="search",
            tool_name="ArxivSearchTool",
            message="Discovered 5 papers for topic 'Attention'",
            status="success",
            duration_ms=420,
            db_path=self.db_path,
        )
        log_id2 = repo.insert_agent_log(
            run_id="run_001",
            event_type="sanitize",
            tool_name="SanitizerTool",
            message="Sanitized abstract with structural boundary tags",
            status="success",
            duration_ms=15,
            db_path=self.db_path,
        )
        self.assertGreater(log_id1, 0)
        self.assertGreater(log_id2, 0)
        run_logs = repo.list_agent_logs(run_id="run_001", db_path=self.db_path)
        self.assertEqual(len(run_logs), 2)
        self.assertIn(run_logs[0]["tool_name"], {"ArxivSearchTool", "SanitizerTool"})

    def test_foreign_key_enforcement(self):
        # 10. Foreign Key Enforcement
        invalid_paper_id = 99999
        with self.assertRaises(sqlite3.IntegrityError):
            repo.insert_analysis(
                paper_id=invalid_paper_id,
                summary="Should fail due to invalid paper_id",
                methodology="N/A",
                key_findings="N/A",
                limitations="N/A",
                model_name="test-model",
                db_path=self.db_path,
            )

    def test_cascade_deletion_behavior(self):
        # 11. Cascade Deletion Behavior
        paper1_id = repo.insert_paper(
            title="Attention Is All You Need",
            authors="Vaswani et al.",
            abstract="Abstract...",
            arxiv_id="1706.03762",
            db_path=self.db_path,
        )
        repo.insert_analysis(
            paper_id=paper1_id,
            summary="Summary",
            methodology="Method",
            key_findings="Findings",
            limitations="Limitations",
            model_name="test-model",
            db_path=self.db_path,
        )
        repo.create_reading_plan(
            paper_id=paper1_id,
            scheduled_date="2026-12-01",
            db_path=self.db_path,
        )

        deleted = repo.delete_paper(paper1_id, db_path=self.db_path)
        self.assertTrue(deleted, "Failed to delete paper!")
        self.assertIsNone(repo.get_paper_by_id(paper1_id, db_path=self.db_path))
        self.assertIsNone(repo.get_analysis_by_paper_id(paper1_id, db_path=self.db_path))
        self.assertEqual(len(repo.list_reading_plans(db_path=self.db_path)), 0)

    def test_transaction_rollback_on_error(self):
        # 12. Transaction Rollback on Error
        p2_id = repo.insert_paper(
            title="Rollback Test Paper",
            authors="Tester",
            abstract="Abstract",
            arxiv_id="2201.00001",
            db_path=self.db_path,
        )
        self.assertIsNotNone(p2_id)

        # Simulate a transaction failure
        try:
            with get_db_context(self.db_path) as conn:
                conn.execute("UPDATE papers SET title = 'Altered Title' WHERE id = ?;", (p2_id,))
                # Deliberately cause error to trigger rollback
                conn.execute(
                    "INSERT INTO papers (id, title, authors, abstract) VALUES (?, 'Dup', 'Dup', 'Dup');",
                    (p2_id,),
                )
        except Exception:
            pass  # Expected to catch rollback

        # Verify title did not change to 'Altered Title'
        p2_fetched = repo.get_paper_by_id(p2_id, db_path=self.db_path)
        self.assertEqual(
            p2_fetched["title"], "Rollback Test Paper", "Transaction rollback failed!"
        )


if __name__ == "__main__":
    unittest.main()
