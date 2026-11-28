"""Database initialization script for ScholarFlow.

Initializes the SQLite database with the full relational schema.
"""

import sys
from typing import Optional
from db.connection import get_db_context, get_db_path
from db.schema import apply_schema


def initialize_database(custom_path: Optional[str] = None) -> str:
    """Initialize database tables and indexes at the specified path or default.
    
    Args:
        custom_path: Optional custom path to SQLite database.
        
    Returns:
        str: Absolute or resolved database path initialized.
    """
    db_path = get_db_path(custom_path)
    with get_db_context(db_path) as conn:
        apply_schema(conn)
    return db_path


if __name__ == "__main__":
    target_path = sys.argv[1] if len(sys.argv) > 1 else None
    initialized_path = initialize_database(target_path)
    print(f"ScholarFlow database successfully initialized at: {initialized_path}")
