"""Database connection manager for ScholarFlow.

Provides SQLite connection factory with foreign key enforcement and row mapping.
"""

import os
import sqlite3
from contextlib import contextmanager
from typing import Generator, Optional
from dotenv import load_dotenv

# Load environment configuration
load_dotenv()

DEFAULT_DB_PATH = os.getenv("DATABASE_PATH", "scholarflow.db")


def get_db_path(custom_path: Optional[str] = None) -> str:
    """Return the absolute or relative path to the SQLite database file."""
    if custom_path:
        return custom_path
    return os.getenv("DATABASE_PATH", DEFAULT_DB_PATH)


def create_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Create a new SQLite connection with foreign keys enabled and Row factory configured.
    
    Args:
        db_path: Optional path to SQLite database. If None, defaults to configured database.
        
    Returns:
        sqlite3.Connection: Configured SQLite database connection.
    """
    path = get_db_path(db_path)
    conn = sqlite3.connect(path, timeout=10.0)
    # Enable WAL mode for concurrent reads/writes and enforce foreign key constraints
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    # Explicit busy timeout (10s) so concurrent writers wait rather than fail
    # immediately with "database is locked".
    conn.execute("PRAGMA busy_timeout = 10000;")
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def get_db_context(db_path: Optional[str] = None) -> Generator[sqlite3.Connection, None, None]:
    """Context manager for safe database transactions.
    
    Automatically commits on success or rolls back on exception, closing connection upon exit.
    
    Yields:
        sqlite3.Connection: Active database connection.
    """
    conn = create_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
