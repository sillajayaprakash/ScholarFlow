"""Repository module for ScholarFlow.

Provides parameterized CRUD operations for:
- Papers (insertion, deduplication by arXiv ID & title, updates, filtering)
- Analyses (saving structured summaries, retrieval by paper)
- Reading Plans (scheduling, status/progress updates, checklist queries)
- Weekly Briefs (archiving and retrieving digests)
- Agent Logs (structured audit trail for autonomous agent monitoring)
"""

import sqlite3
from typing import Any, Dict, List, Optional
from db.connection import get_db_context


# =====================================================================
# 1. PAPERS CRUD
# =====================================================================

def paper_exists_by_arxiv_id(arxiv_id: str, db_path: Optional[str] = None) -> bool:
    """Check if a paper with the given arXiv ID already exists in the database."""
    if not arxiv_id:
        return False
    with get_db_context(db_path) as conn:
        cursor = conn.execute("SELECT 1 FROM papers WHERE arxiv_id = ? LIMIT 1;", (arxiv_id.strip(),))
        return cursor.fetchone() is not None


def paper_exists_by_title(title: str, db_path: Optional[str] = None) -> bool:
    """Check if a paper with normalized matching title already exists."""
    if not title:
        return False
    normalized = title.strip().lower()
    with get_db_context(db_path) as conn:
        cursor = conn.execute("SELECT 1 FROM papers WHERE LOWER(TRIM(title)) = ? LIMIT 1;", (normalized,))
        return cursor.fetchone() is not None


def insert_paper(
    title: str,
    authors: str,
    abstract: str,
    arxiv_id: Optional[str] = None,
    published_date: Optional[str] = None,
    updated_date: Optional[str] = None,
    source: str = "arxiv",
    paper_url: Optional[str] = None,
    pdf_url: Optional[str] = None,
    categories: Optional[str] = None,
    relevance_score: Optional[float] = None,
    status: str = "unread",
    is_favorite: bool = False,
    db_path: Optional[str] = None,
) -> Optional[int]:
    """Insert a new paper into the library.
    
    Prevents duplicate inserts when arxiv_id is present and already registered.
    
    Returns:
        Optional[int]: The inserted paper's ID, or None if already exists.
    """
    cleaned_arxiv_id = arxiv_id.strip() if arxiv_id else None
    
    # Check duplicate arXiv ID
    if cleaned_arxiv_id and paper_exists_by_arxiv_id(cleaned_arxiv_id, db_path=db_path):
        return None

    query = """
    INSERT INTO papers (
        arxiv_id, title, authors, abstract, published_date, updated_date,
        source, paper_url, pdf_url, categories, relevance_score, status, is_favorite
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
    """
    params = (
        cleaned_arxiv_id,
        title.strip(),
        authors.strip(),
        abstract.strip(),
        published_date,
        updated_date,
        source,
        paper_url,
        pdf_url,
        categories,
        relevance_score,
        status,
        1 if is_favorite else 0,
    )
    
    with get_db_context(db_path) as conn:
        try:
            cursor = conn.execute(query, params)
            return cursor.lastrowid
        except sqlite3.IntegrityError:
            # Handles race condition or unique constraint violation gracefully
            return None


def get_paper_by_id(paper_id: int, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Retrieve a single paper by its primary key ID."""
    with get_db_context(db_path) as conn:
        cursor = conn.execute("SELECT * FROM papers WHERE id = ?;", (paper_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def get_paper_by_arxiv_id(arxiv_id: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Retrieve a single paper by its unique arXiv ID."""
    with get_db_context(db_path) as conn:
        cursor = conn.execute("SELECT * FROM papers WHERE arxiv_id = ?;", (arxiv_id.strip(),))
        row = cursor.fetchone()
        return dict(row) if row else None


def list_papers(
    status: Optional[str] = None,
    is_favorite: Optional[bool] = None,
    search_query: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """List papers with optional status, favorite, and full-text keyword filtering."""
    sql = "SELECT * FROM papers WHERE 1=1"
    params: List[Any] = []

    if status:
        sql += " AND status = ?"
        params.append(status)

    if is_favorite is not None:
        sql += " AND is_favorite = ?"
        params.append(1 if is_favorite else 0)

    if search_query:
        sql += " AND (title LIKE ? OR authors LIKE ? OR abstract LIKE ?)"
        wildcard = f"%{search_query.strip()}%"
        params.extend([wildcard, wildcard, wildcard])

    sql += " ORDER BY created_at DESC LIMIT ? OFFSET ?;"
    params.extend([limit, offset])

    with get_db_context(db_path) as conn:
        cursor = conn.execute(sql, tuple(params))
        return [dict(row) for row in cursor.fetchall()]


def count_papers(db_path: Optional[str] = None, status: Optional[str] = None) -> int:
    """Return the total number of papers, optionally filtered by status."""
    sql = "SELECT COUNT(*) FROM papers"
    params: List[Any] = []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    with get_db_context(db_path) as conn:
        cursor = conn.execute(sql, tuple(params))
        return cursor.fetchone()[0]


def count_reading_plans(db_path: Optional[str] = None, status: Optional[str] = None) -> int:
    """Return the total number of reading plans, optionally filtered by status."""
    sql = "SELECT COUNT(*) FROM reading_plans"
    params: List[Any] = []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    with get_db_context(db_path) as conn:
        cursor = conn.execute(sql, tuple(params))
        return cursor.fetchone()[0]


def count_weekly_briefs(db_path: Optional[str] = None) -> int:
    """Return the total number of weekly briefs in the database."""
    with get_db_context(db_path) as conn:
        cursor = conn.execute("SELECT COUNT(*) FROM weekly_briefs;")
        return cursor.fetchone()[0]


def update_paper_status(paper_id: int, status: str, db_path: Optional[str] = None) -> bool:
    """Update paper reading/analysis status (unread, reading, analyzed, archived).

    This is the trusted internal pathway: it is used by the analysis orchestrator
    to apply the system-managed ``quarantined`` state and must remain unguarded.
    """
    with get_db_context(db_path) as conn:
        cursor = conn.execute("UPDATE papers SET status = ? WHERE id = ?;", (status, paper_id))
        return cursor.rowcount > 0


def update_paper_status_unless_quarantined(
    paper_id: int, status: str, db_path: Optional[str] = None
) -> str:
    """Update status only while the paper is not quarantined.

    Used by the user-facing API. The guard and the write happen in one statement
    so a concurrent workflow cannot quarantine a paper between the check and the
    update.

    Returns ``"updated"``, ``"not_found"``, or ``"protected"``.
    """
    with get_db_context(db_path) as conn:
        cursor = conn.execute(
            "UPDATE papers SET status = ? WHERE id = ? AND status != 'quarantined';",
            (status, paper_id),
        )
        if cursor.rowcount > 0:
            return "updated"
        row = conn.execute(
            "SELECT 1 FROM papers WHERE id = ?;", (paper_id,)
        ).fetchone()
        return "protected" if row is not None else "not_found"


def toggle_paper_favorite(paper_id: int, is_favorite: bool, db_path: Optional[str] = None) -> bool:
    """Update paper bookmark / favorite status."""
    with get_db_context(db_path) as conn:
        cursor = conn.execute(
            "UPDATE papers SET is_favorite = ? WHERE id = ?;",
            (1 if is_favorite else 0, paper_id),
        )
        return cursor.rowcount > 0


def update_paper_relevance_score(paper_id: int, score: float, db_path: Optional[str] = None) -> bool:
    """Update relevance score for a paper."""
    with get_db_context(db_path) as conn:
        cursor = conn.execute(
            "UPDATE papers SET relevance_score = ? WHERE id = ?;",
            (score, paper_id),
        )
        return cursor.rowcount > 0


def delete_paper(paper_id: int, db_path: Optional[str] = None) -> bool:
    """Delete a paper by ID (cascades to analyses and reading plans)."""
    with get_db_context(db_path) as conn:
        cursor = conn.execute("DELETE FROM papers WHERE id = ?;", (paper_id,))
        return cursor.rowcount > 0


# =====================================================================
# 2. AI ANALYSES CRUD
# =====================================================================

def insert_analysis(
    paper_id: int,
    summary: str,
    methodology: str,
    key_findings: str,
    limitations: str,
    model_name: str,
    research_problem: Optional[str] = None,
    contributions: Optional[str] = None,
    relevance_explanation: Optional[str] = None,
    db_path: Optional[str] = None,
) -> int:
    """Insert structured AI paper breakdown for an existing paper."""
    query = """
    INSERT INTO analyses (
        paper_id, summary, research_problem, methodology,
        key_findings, limitations, contributions, relevance_explanation, model_name
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
    """
    params = (
        paper_id,
        summary.strip(),
        research_problem.strip() if research_problem else None,
        methodology.strip(),
        key_findings.strip(),
        limitations.strip(),
        contributions.strip() if contributions else None,
        relevance_explanation.strip() if relevance_explanation else None,
        model_name.strip(),
    )
    with get_db_context(db_path) as conn:
        existing = conn.execute(
            "SELECT id FROM analyses WHERE paper_id = ? ORDER BY id LIMIT 1;",
            (paper_id,),
        ).fetchone()
        if existing is not None:
            # Idempotent re-analysis: update the existing record instead of
            # inserting a duplicate row for the same paper.
            analysis_id = existing["id"]
            conn.execute(
                """
                UPDATE analyses SET
                    summary = ?, research_problem = ?, methodology = ?,
                    key_findings = ?, limitations = ?, contributions = ?,
                    relevance_explanation = ?, model_name = ?
                WHERE id = ?;
                """,
                params[1:] + (analysis_id,),
            )
        else:
            cursor = conn.execute(query, params)
            analysis_id = cursor.lastrowid
        # Automatically update the paper's status to 'analyzed'
        conn.execute("UPDATE papers SET status = 'analyzed' WHERE id = ?;", (paper_id,))
        return analysis_id


def get_analysis_by_paper_id(paper_id: int, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Retrieve the AI breakdown associated with a specific paper."""
    with get_db_context(db_path) as conn:
        cursor = conn.execute(
            "SELECT * FROM analyses WHERE paper_id = ? ORDER BY created_at DESC LIMIT 1;",
            (paper_id,),
        )
        row = cursor.fetchone()
        return dict(row) if row else None


# =====================================================================
# 3. READING PLANS CRUD
# =====================================================================

def create_reading_plan(
    paper_id: int,
    scheduled_date: str,
    priority: str = "medium",
    status: str = "pending",
    estimated_minutes: int = 30,
    progress_percent: int = 0,
    notes: Optional[str] = None,
    db_path: Optional[str] = None,
) -> int:
    """Schedule a reading milestone for a paper."""
    query = """
    INSERT INTO reading_plans (
        paper_id, scheduled_date, priority, status, estimated_minutes, progress_percent, notes
    ) VALUES (?, ?, ?, ?, ?, ?, ?);
    """
    params = (
        paper_id,
        scheduled_date,
        priority,
        status,
        estimated_minutes,
        progress_percent,
        notes,
    )
    with get_db_context(db_path) as conn:
        cursor = conn.execute(query, params)
        return cursor.lastrowid


def list_reading_plans(
    status: Optional[str] = None,
    limit: int = 200,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Retrieve reading plans joined with paper metadata for UI rendering.

    The result set is hard-capped at ``limit`` rows (default 200). Invalid or
    excessive limits are clamped to the 200-record maximum so the cap cannot be
    bypassed.
    """
    try:
        effective_limit = int(limit)
    except (TypeError, ValueError):
        effective_limit = 200
    if effective_limit < 1:
        effective_limit = 200
    effective_limit = min(effective_limit, 200)
    sql = """
    SELECT
        rp.id AS plan_id,
        rp.paper_id,
        rp.scheduled_date,
        rp.priority,
        rp.status AS plan_status,
        rp.estimated_minutes,
        rp.progress_percent,
        rp.notes,
        rp.created_at,
        rp.completed_at,
        p.title,
        p.authors,
        p.pdf_url,
        p.arxiv_id
    FROM reading_plans rp
    JOIN papers p ON rp.paper_id = p.id
    WHERE 1=1
    """
    params: List[Any] = []
    if status:
        sql += " AND rp.status = ?"
        params.append(status)

    sql += " ORDER BY rp.scheduled_date ASC LIMIT ?;"
    params.append(effective_limit)

    with get_db_context(db_path) as conn:
        cursor = conn.execute(sql, tuple(params))
        return [dict(row) for row in cursor.fetchall()]


def update_reading_plan_status(
    plan_id: int,
    status: str,
    progress_percent: Optional[int] = None,
    notes: Optional[str] = None,
    db_path: Optional[str] = None,
) -> bool:
    """Update progress, status, and completion timestamp on a reading plan.

    When a plan is completed, ``completed_at`` is stamped and progress defaults
    to 100%. When a completed plan is reopened to ``in_progress`` or ``pending``,
    ``completed_at`` is cleared and progress resets to 0% unless an explicit
    ``progress_percent`` is supplied.
    """
    with get_db_context(db_path) as conn:
        row = conn.execute(
            "SELECT status FROM reading_plans WHERE id = ?;",
            (plan_id,),
        ).fetchone()
        if row is None:
            return False

        current_status = row["status"]
        updates = ["status = ?"]
        params: List[Any] = [status]

        if status.lower() == "completed":
            updates.append("completed_at = CURRENT_TIMESTAMP")
            if progress_percent is None:
                updates.append("progress_percent = 100")
        elif (
            current_status.lower() == "completed"
            and status.lower() in ("in_progress", "pending")
        ):
            # Reopening a completed plan: clear completion metadata.
            updates.append("completed_at = NULL")
            if progress_percent is None:
                updates.append("progress_percent = 0")

        if progress_percent is not None:
            updates.append("progress_percent = ?")
            params.append(progress_percent)

        if notes is not None:
            updates.append("notes = ?")
            params.append(notes)

        params.append(plan_id)
        sql = f"UPDATE reading_plans SET {', '.join(updates)} WHERE id = ?;"

        cursor = conn.execute(sql, tuple(params))
        return cursor.rowcount > 0


# =====================================================================
# 4. WEEKLY BRIEFS CRUD
# =====================================================================

def insert_weekly_brief(
    week_start: str,
    week_end: str,
    content: str,
    papers_analyzed: int = 0,
    db_path: Optional[str] = None,
) -> int:
    """Store an autonomous weekly research intelligence brief."""
    query = """
    INSERT INTO weekly_briefs (week_start, week_end, content, papers_analyzed)
    VALUES (?, ?, ?, ?);
    """
    params = (week_start, week_end, content.strip(), papers_analyzed)
    with get_db_context(db_path) as conn:
        cursor = conn.execute(query, params)
        return cursor.lastrowid


def list_weekly_briefs(limit: int = 20, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Retrieve archived weekly briefs in descending order."""
    query = "SELECT * FROM weekly_briefs ORDER BY week_start DESC LIMIT ?;"
    with get_db_context(db_path) as conn:
        cursor = conn.execute(query, (limit,))
        return [dict(row) for row in cursor.fetchall()]


def get_weekly_brief_by_id(brief_id: int, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Retrieve a specific weekly brief by ID."""
    with get_db_context(db_path) as conn:
        cursor = conn.execute("SELECT * FROM weekly_briefs WHERE id = ?;", (brief_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


# =====================================================================
# 5. AGENT LOGS CRUD
# =====================================================================

def insert_agent_log(
    run_id: str,
    event_type: str,
    tool_name: str,
    message: str,
    status: str,
    input_summary: Optional[str] = None,
    output_summary: Optional[str] = None,
    duration_ms: int = 0,
    db_path: Optional[str] = None,
) -> int:
    """Append a structured log entry for agent monitor transparency."""
    query = """
    INSERT INTO agent_logs (
        run_id, event_type, tool_name, message, input_summary, output_summary, status, duration_ms
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
    """
    params = (
        run_id,
        event_type,
        tool_name,
        message,
        input_summary,
        output_summary,
        status,
        duration_ms,
    )
    with get_db_context(db_path) as conn:
        cursor = conn.execute(query, params)
        return cursor.lastrowid


def list_agent_logs(
    run_id: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 100,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch recent execution logs for display in the Agent Monitor console."""
    sql = "SELECT * FROM agent_logs WHERE 1=1"
    params: List[Any] = []

    if run_id:
        sql += " AND run_id = ?"
        params.append(run_id)

    if status:
        sql += " AND status = ?"
        params.append(status)

    sql += " ORDER BY created_at DESC, id DESC LIMIT ?;"
    params.append(limit)

    with get_db_context(db_path) as conn:
        cursor = conn.execute(sql, tuple(params))
        return [dict(row) for row in cursor.fetchall()]
