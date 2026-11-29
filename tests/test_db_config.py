"""Stage 7.4 S5.2 SQLite configuration tests.

Uses an isolated temporary database. No production database access.
"""

import os
import shutil
import sqlite3
import tempfile
import unittest

_TEMP_DIR = tempfile.mkdtemp(prefix="scholarflow_dbconfig_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "dbconfig.db")

from db.connection import create_connection, get_db_context  # noqa: E402
from db.init_db import initialize_database  # noqa: E402


class DbConfigTests(unittest.TestCase):
    def setUp(self):
        self._orig = os.environ.get("DATABASE_PATH")
        self.db = os.path.join(_TEMP_DIR, f"dbconfig_{self._testMethodName}.db")
        os.environ["DATABASE_PATH"] = self.db
        initialize_database()

    def tearDown(self):
        if self._orig is None:
            os.environ.pop("DATABASE_PATH", None)
        else:
            os.environ["DATABASE_PATH"] = self._orig

    def test_journal_mode_wal(self):
        conn = create_connection()
        try:
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            self.assertEqual(mode.lower(), "wal")
        finally:
            conn.close()

    def test_busy_timeout_explicit(self):
        conn = create_connection()
        try:
            self.assertEqual(conn.execute("PRAGMA busy_timeout;").fetchone()[0], 10000)
        finally:
            conn.close()

    def test_foreign_keys_enabled(self):
        conn = create_connection()
        try:
            self.assertEqual(conn.execute("PRAGMA foreign_keys;").fetchone()[0], 1)
        finally:
            conn.close()

    def test_repeated_initialization_is_safe(self):
        path = initialize_database()
        self.assertTrue(os.path.exists(path))
        # Second call on the existing database must not error or drop tables.
        initialize_database()
        conn = create_connection()
        try:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table';"
                )
            }
            self.assertIn("papers", tables)
            self.assertIn("reading_plans", tables)
        finally:
            conn.close()

    def test_context_commits_and_closes(self):
        initialize_database()
        with get_db_context() as conn:
            conn.execute(
                "INSERT INTO papers (title, authors, abstract) VALUES (?, ?, ?);",
                ("T", "A", "abs"),
            )
        # New connection sees the committed row.
        conn = create_connection()
        try:
            count = conn.execute("SELECT COUNT(*) FROM papers;").fetchone()[0]
            self.assertEqual(count, 1)
        finally:
            conn.close()

    def test_context_rolls_back_on_error(self):
        initialize_database()
        with self.assertRaises(RuntimeError):
            with get_db_context() as conn:
                conn.execute(
                    "INSERT INTO papers (title, authors, abstract) VALUES (?, ?, ?);",
                    ("T2", "A", "abs"),
                )
                raise RuntimeError("boom")
        conn = create_connection()
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM papers WHERE title = ?;", ("T2",)
            ).fetchone()[0]
            self.assertEqual(count, 0)
        finally:
            conn.close()


def tearDownModule():
    shutil.rmtree(_TEMP_DIR, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()