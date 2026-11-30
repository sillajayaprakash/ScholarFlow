"""Schema definition and table creation DDL for ScholarFlow.

Defines tables:
- papers: Ingested academic pre-prints and literature.
- analyses: Deep AI breakdowns (summary, method, findings, limitations).
- reading_plans: User study schedules, milestones, and task checklists.
- weekly_briefs: Autonomous synthesized digests across research batches.
- agent_logs: Transparent audit trail for tool executions and safety limits.
"""

SCHEMA_STATEMENTS = (
    """
    -- 1. Papers Table
    CREATE TABLE IF NOT EXISTS papers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        arxiv_id TEXT UNIQUE,
        title TEXT NOT NULL,
        authors TEXT NOT NULL,
        abstract TEXT NOT NULL,
        published_date TEXT,
        updated_date TEXT,
        source TEXT NOT NULL DEFAULT 'arxiv',
        paper_url TEXT,
        pdf_url TEXT,
        categories TEXT,
        relevance_score REAL,
        status TEXT NOT NULL DEFAULT 'unread', -- unread, reading, analyzed, archived
        is_favorite INTEGER NOT NULL DEFAULT 0, -- 0 = false, 1 = true
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    -- 2. AI Analyses Table
    CREATE TABLE IF NOT EXISTS analyses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        paper_id INTEGER NOT NULL,
        summary TEXT NOT NULL,
        research_problem TEXT,
        methodology TEXT NOT NULL,
        key_findings TEXT NOT NULL,
        limitations TEXT NOT NULL,
        contributions TEXT,
        relevance_explanation TEXT,
        model_name TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (paper_id) REFERENCES papers (id) ON DELETE CASCADE
    )
    """,
    """
    -- 3. Reading Plans Table
    CREATE TABLE IF NOT EXISTS reading_plans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        paper_id INTEGER NOT NULL,
        scheduled_date TEXT NOT NULL,
        priority TEXT NOT NULL DEFAULT 'medium', -- low, medium, high
        status TEXT NOT NULL DEFAULT 'pending', -- pending, in_progress, completed
        estimated_minutes INTEGER DEFAULT 30,
        progress_percent INTEGER NOT NULL DEFAULT 0,
        notes TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        completed_at TIMESTAMP,
        FOREIGN KEY (paper_id) REFERENCES papers (id) ON DELETE CASCADE
    )
    """,
    """
    -- 4. Weekly Research Briefs Table
    CREATE TABLE IF NOT EXISTS weekly_briefs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        week_start TEXT NOT NULL,
        week_end TEXT NOT NULL,
        content TEXT NOT NULL,
        papers_analyzed INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    -- 5. Agent Logs Table
    CREATE TABLE IF NOT EXISTS agent_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL,
        event_type TEXT NOT NULL, -- search, deduplicate, sanitize, analysis, brief, error, stop
        tool_name TEXT NOT NULL,
        message TEXT NOT NULL,
        input_summary TEXT,
        output_summary TEXT,
        status TEXT NOT NULL, -- success, warning, error, cancelled
        duration_ms INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    -- Indexes for performance & rapid query lookups
    CREATE INDEX IF NOT EXISTS idx_papers_arxiv_id ON papers(arxiv_id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_papers_status ON papers(status)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_papers_created_at ON papers(created_at)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_analyses_paper_id ON analyses(paper_id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_reading_plans_paper_id ON reading_plans(paper_id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_reading_plans_status ON reading_plans(status)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_logs_run_id ON agent_logs(run_id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_logs_created_at ON agent_logs(created_at)
    """,
)


def apply_schema(connection) -> None:
    """Execute DDL statements to create database tables and indexes."""
    for statement in SCHEMA_STATEMENTS:
        connection.execute(statement)
