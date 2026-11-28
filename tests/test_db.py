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

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from db.init_db import initialize_database
from db.connection import get_db_context
import db.repository as repo


def run_database_tests():
    print("=" * 60)
    print("Starting ScholarFlow Database Verification Suite")
    print("=" * 60)

    # Create temporary database file
    temp_dir = tempfile.mkdtemp()
    test_db = os.path.join(temp_dir, "test_scholarflow.db")

    try:
        # 1. Initialize Database
        print("[TEST 1] Initializing database...")
        init_path = initialize_database(test_db)
        assert os.path.exists(test_db), "Database file was not created!"
        print(f"  -> Database created at {init_path}")

        # Verify tables created
        with get_db_context(test_db) as conn:
            cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table';")
            tables = {row["name"] for row in cursor.fetchall()}
            expected_tables = {"papers", "analyses", "reading_plans", "weekly_briefs", "agent_logs"}
            assert expected_tables.issubset(tables), f"Missing tables! Found: {tables}"
        print("  -> Table verification: PASSED (All 5 tables verified)")

        # 2. Paper Insertion & Retrieval
        print("[TEST 2] Testing paper insertion and retrieval...")
        paper1_id = repo.insert_paper(
            title="Attention Is All You Need",
            authors="Vaswani et al.",
            abstract="The dominant sequence transduction models are based on complex recurrent or convolutional neural networks...",
            arxiv_id="1706.03762",
            published_date="2017-06-12",
            categories="cs.CL, cs.AI",
            pdf_url="https://arxiv.org/pdf/1706.03762.pdf",
            db_path=test_db,
        )
        assert paper1_id is not None and paper1_id > 0, "Failed to insert paper1!"
        
        fetched_p1 = repo.get_paper_by_id(paper1_id, db_path=test_db)
        assert fetched_p1 is not None, "Failed to fetch paper by ID!"
        assert fetched_p1["title"] == "Attention Is All You Need"
        assert fetched_p1["arxiv_id"] == "1706.03762"
        assert fetched_p1["status"] == "unread"
        assert fetched_p1["is_favorite"] == 0
        print(f"  -> Paper insert & fetch: PASSED (ID: {paper1_id})")

        # 3. Duplicate arXiv ID Prevention
        print("[TEST 3] Testing duplicate arXiv ID prevention...")
        dup_paper_id = repo.insert_paper(
            title="Attention Is All You Need (Duplicate Attempt)",
            authors="Different Author",
            abstract="Different abstract...",
            arxiv_id="1706.03762",  # Same arXiv ID
            db_path=test_db,
        )
        assert dup_paper_id is None, "Duplicate paper with same arXiv ID was mistakenly inserted!"
        assert repo.paper_exists_by_arxiv_id("1706.03762", db_path=test_db) is True
        print("  -> Duplicate arXiv prevention: PASSED (Duplicate rejected cleanly)")

        # 4. Title-based Duplicate Check
        print("[TEST 4] Testing title-based duplicate check...")
        assert repo.paper_exists_by_title("attention is all you need", db_path=test_db) is True
        assert repo.paper_exists_by_title("Non-Existent Paper Title", db_path=test_db) is False
        print("  -> Title-based duplicate detection: PASSED")

        # 5. Paper Updates (Status, Favorite, Relevance Score)
        print("[TEST 5] Testing paper updates...")
        status_updated = repo.update_paper_status(paper1_id, "reading", db_path=test_db)
        fav_updated = repo.toggle_paper_favorite(paper1_id, True, db_path=test_db)
        score_updated = repo.update_paper_relevance_score(paper1_id, 4.8, db_path=test_db)
        assert status_updated and fav_updated and score_updated, "Update operations failed!"
        
        updated_p1 = repo.get_paper_by_id(paper1_id, db_path=test_db)
        assert updated_p1["status"] == "reading"
        assert updated_p1["is_favorite"] == 1
        assert updated_p1["relevance_score"] == 4.8
        print("  -> Paper status, favorite, and score updates: PASSED")

        # 6. AI Analysis Insertion & Retrieval
        print("[TEST 6] Testing AI analysis insertion and retrieval...")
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
            db_path=test_db,
        )
        assert analysis_id > 0, "Failed to insert analysis!"
        fetched_analysis = repo.get_analysis_by_paper_id(paper1_id, db_path=test_db)
        assert fetched_analysis is not None, "Failed to retrieve analysis!"
        assert fetched_analysis["model_name"] == "gemini-2.5-flash"
        
        # Verify paper status automatically transitioned to 'analyzed'
        paper_after_analysis = repo.get_paper_by_id(paper1_id, db_path=test_db)
        assert paper_after_analysis["status"] == "analyzed"
        print("  -> AI analysis insertion, retrieval, and status sync: PASSED")

        # 7. Reading Plan Creation & Progress Update
        print("[TEST 7] Testing reading plan CRUD...")
        plan_id = repo.create_reading_plan(
            paper_id=paper1_id,
            scheduled_date="2026-12-01",
            priority="high",
            estimated_minutes=45,
            notes="Focus specifically on section 3.2 multi-head attention.",
            db_path=test_db,
        )
        assert plan_id > 0, "Failed to create reading plan!"
        
        plans = repo.list_reading_plans(status="pending", db_path=test_db)
        assert len(plans) == 1, f"Expected 1 plan, found {len(plans)}"
        assert plans[0]["title"] == "Attention Is All You Need"
        assert plans[0]["priority"] == "high"

        # Update plan to completed
        repo.update_reading_plan_status(plan_id, "completed", progress_percent=100, db_path=test_db)
        completed_plans = repo.list_reading_plans(status="completed", db_path=test_db)
        assert len(completed_plans) == 1
        assert completed_plans[0]["completed_at"] is not None
        print("  -> Reading plan creation, join query, and completion update: PASSED")

        # 8. Weekly Brief Insertion & Retrieval
        print("[TEST 8] Testing weekly brief insertion and listing...")
        brief_id = repo.insert_weekly_brief(
            week_start="2026-11-20",
            week_end="2026-11-27",
            content="# Weekly Research Brief\n\nAnalyzed groundbreaking attention mechanisms.",
            papers_analyzed=1,
            db_path=test_db,
        )
        assert brief_id > 0, "Failed to insert weekly brief!"
        briefs = repo.list_weekly_briefs(db_path=test_db)
        assert len(briefs) == 1
        assert briefs[0]["papers_analyzed"] == 1
        print("  -> Weekly brief storage and retrieval: PASSED")

        # 9. Agent Logs Insertion & Filtering
        print("[TEST 9] Testing agent logs recording and audit trail...")
        log_id1 = repo.insert_agent_log(
            run_id="run_001",
            event_type="search",
            tool_name="ArxivSearchTool",
            message="Discovered 5 papers for topic 'Attention'",
            status="success",
            duration_ms=420,
            db_path=test_db,
        )
        log_id2 = repo.insert_agent_log(
            run_id="run_001",
            event_type="sanitize",
            tool_name="SanitizerTool",
            message="Sanitized abstract with structural boundary tags",
            status="success",
            duration_ms=15,
            db_path=test_db,
        )
        assert log_id1 > 0 and log_id2 > 0
        run_logs = repo.list_agent_logs(run_id="run_001", db_path=test_db)
        assert len(run_logs) == 2
        assert run_logs[0]["tool_name"] in {"ArxivSearchTool", "SanitizerTool"}
        print("  -> Agent log recording and query filtering: PASSED")

        # 10. Foreign Key Enforcement
        print("[TEST 10] Testing foreign key enforcement...")
        invalid_paper_id = 99999
        fk_failed = False
        try:
            repo.insert_analysis(
                paper_id=invalid_paper_id,
                summary="Should fail due to invalid paper_id",
                methodology="N/A",
                key_findings="N/A",
                limitations="N/A",
                model_name="test-model",
                db_path=test_db,
            )
        except sqlite3.IntegrityError:
            fk_failed = True
        assert fk_failed is True, "Foreign key constraint was not enforced for non-existent paper_id!"
        print("  -> Foreign key enforcement: PASSED (Invalid foreign key blocked)")

        # 11. Cascade Deletion Behavior
        print("[TEST 11] Testing cascade deletion behavior...")
        deleted = repo.delete_paper(paper1_id, db_path=test_db)
        assert deleted is True, "Failed to delete paper!"
        assert repo.get_paper_by_id(paper1_id, db_path=test_db) is None
        assert repo.get_analysis_by_paper_id(paper1_id, db_path=test_db) is None
        assert len(repo.list_reading_plans(db_path=test_db)) == 0
        print("  -> Cascade deletion: PASSED (Child analysis and reading plan cleanly removed)")

        # 12. Transaction Rollback on Error
        print("[TEST 12] Testing transaction rollback...")
        p2_id = repo.insert_paper(
            title="Rollback Test Paper",
            authors="Tester",
            abstract="Abstract",
            arxiv_id="2201.00001",
            db_path=test_db,
        )
        assert p2_id is not None
        
        # Simulate a transaction failure
        try:
            with get_db_context(test_db) as conn:
                conn.execute("UPDATE papers SET title = 'Altered Title' WHERE id = ?;", (p2_id,))
                # Deliberately cause error to trigger rollback
                conn.execute("INSERT INTO papers (id, title, authors, abstract) VALUES (?, 'Dup', 'Dup', 'Dup');", (p2_id,))
        except Exception:
            pass  # Expected to catch rollback
        
        # Verify title did not change to 'Altered Title'
        p2_fetched = repo.get_paper_by_id(p2_id, db_path=test_db)
        assert p2_fetched["title"] == "Rollback Test Paper", "Transaction rollback failed!"
        print("  -> Transaction rollback: PASSED")

        print("=" * 60)
        print("ALL 12 DATABASE TESTS PASSED SUCCESSFULLY!")
        print("=" * 60)
        return True

    finally:
        # Cleanup temporary test database files
        if os.path.exists(test_db):
            try:
                os.remove(test_db)
            except Exception:
                pass
        try:
            os.rmdir(temp_dir)
        except Exception:
            pass


if __name__ == "__main__":
    success = run_database_tests()
    if not success:
        sys.exit(1)
