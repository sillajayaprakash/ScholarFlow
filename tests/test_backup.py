"""Phase 6.7 backup/restore tests using disposable temporary databases only."""

import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

from db import backup, repository


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sf_backup_")
        self.db = os.path.join(self.dir, "source.db")
        from db.init_db import initialize_database

        initialize_database(self.db)
        for i in range(3):
            pid = repository.insert_paper(
                title=f"P{i}", authors="A", abstract="x", arxiv_id=f"b-{i}", db_path=self.db
            )
            repository.create_reading_plan(paper_id=pid, scheduled_date="2026-01-01", db_path=self.db)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _snapshot(self, path):
        with open(path, "rb") as handle:
            return handle.read()

    def test_backup_creates_verified_copy(self):
        dest = backup.backup_database(db_path=self.db, directory=self.dir)
        self.assertTrue(os.path.exists(dest))
        ok, errors = backup.verify_backup(dest)
        self.assertTrue(ok, errors)
        conn = sqlite3.connect(dest)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM papers;").fetchone()[0], 3)
        finally:
            conn.close()

    def test_backup_refuses_overwrite(self):
        dest = backup.backup_database(db_path=self.db, directory=self.dir)
        with self.assertRaises(FileExistsError):
            backup.backup_database(dest_path=dest, db_path=self.db)

    def test_backup_includes_uncheckpointed_wal(self):
        conn = sqlite3.connect(self.db)
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute(
                "INSERT INTO papers (title, authors, abstract, arxiv_id) VALUES (?,?,?,?);",
                ("WAL", "A", "x", "wal-1"),
            )
            conn.commit()
            dest = backup.backup_database(db_path=self.db, directory=self.dir)
        finally:
            conn.close()
        check = sqlite3.connect(dest)
        try:
            self.assertEqual(check.execute("SELECT COUNT(*) FROM papers;").fetchone()[0], 4)
        finally:
            check.close()

    def test_restore_refuses_existing_target_unchanged(self):
        dest = backup.backup_database(db_path=self.db, directory=self.dir)
        wal = self.db + "-wal"
        shm = self.db + "-shm"
        for sidecar in (wal, shm):
            with open(sidecar, "wb") as handle:
                handle.write(b"sidecar")
        before = self._snapshot(self.db)
        before_wal = self._snapshot(wal)
        before_shm = self._snapshot(shm)

        with self.assertRaises(FileExistsError):
            backup.restore_backup(dest, target_path=self.db)

        self.assertEqual(self._snapshot(self.db), before)
        self.assertEqual(self._snapshot(wal), before_wal)
        self.assertEqual(self._snapshot(shm), before_shm)

    def test_restore_to_new_destination_works(self):
        dest = backup.backup_database(db_path=self.db, directory=self.dir)
        target = os.path.join(self.dir, "restored.db")
        backup.restore_backup(dest, target_path=target)
        ok, errors = backup.verify_backup(target)
        self.assertTrue(ok, errors)
        conn = sqlite3.connect(target)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM papers;").fetchone()[0], 3)
        finally:
            conn.close()

    def test_invalid_backup_rejected(self):
        bad = os.path.join(self.dir, "bad.db")
        with open(bad, "wb") as handle:
            handle.write(b"not a database")
        ok, errors = backup.verify_backup(bad)
        self.assertFalse(ok)
        with self.assertRaises(ValueError):
            backup.restore_backup(bad, target_path=os.path.join(self.dir, "out.db"))

    def test_backup_failure_cleans_temp(self):
        target = os.path.join(self.dir, "out.db")
        real_connect = sqlite3.connect
        seen = {"n": 0}

        class FakeConn:
            def backup(self, _dest):
                raise sqlite3.Error("boom")

            def close(self):
                pass

        def fake_connect(path, *args, **kwargs):
            if path == self.db:
                seen["n"] += 1
                if seen["n"] > 1:
                    return FakeConn()
            return real_connect(path, *args, **kwargs)

        with mock.patch.object(backup.sqlite3, "connect", side_effect=fake_connect):
            with self.assertRaises(sqlite3.Error):
                backup.restore_backup(self.db, target_path=target)
        self.assertFalse(os.path.exists(target))
        self.assertEqual([n for n in os.listdir(self.dir) if n.startswith(".restore-")], [])

    def test_replace_failure_cleans_temp(self):
        dest = backup.backup_database(db_path=self.db, directory=self.dir)
        target = os.path.join(self.dir, "out.db")
        with mock.patch.object(backup.os, "replace", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                backup.restore_backup(dest, target_path=target)
        self.assertFalse(os.path.exists(target))
        self.assertEqual([n for n in os.listdir(self.dir) if n.startswith(".restore-")], [])

    def test_concurrent_restore_is_guarded(self):
        dest = backup.backup_database(db_path=self.db, directory=self.dir)
        target = os.path.join(self.dir, "race.db")
        results = []

        def worker():
            try:
                backup.restore_backup(dest, target_path=target)
                results.append("ok")
            except FileExistsError:
                results.append("refused")

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), ["ok", "refused"])
        ok, _ = backup.verify_backup(target)
        self.assertTrue(ok)

    def test_verify_backup_nonexistent_path_returns_false_without_creating_file(self):
        missing = os.path.join(self.dir, "does-not-exist.db")
        self.assertFalse(os.path.exists(missing))
        ok, errors = backup.verify_backup(missing)
        self.assertFalse(ok)
        self.assertEqual(errors, [])
        # Verification must never create the file as a side effect.
        self.assertFalse(os.path.exists(missing))

    def test_verify_backup_directory_path_returns_false(self):
        ok, errors = backup.verify_backup(self.dir)
        self.assertFalse(ok)
        self.assertEqual(errors, [])

    def test_verify_backup_empty_file_returns_false(self):
        empty = os.path.join(self.dir, "empty.db")
        with open(empty, "wb") as handle:
            handle.write(b"")
        ok, errors = backup.verify_backup(empty)
        self.assertFalse(ok)
        self.assertEqual(errors, [])

    def test_verify_backup_invalid_sqlite_returns_false(self):
        bad = os.path.join(self.dir, "bad.db")
        with open(bad, "wb") as handle:
            handle.write(b"not a database")
        ok, errors = backup.verify_backup(bad)
        self.assertFalse(ok)

    def test_verify_backup_valid_backup_returns_true(self):
        dest = backup.backup_database(db_path=self.db, directory=self.dir)
        ok, errors = backup.verify_backup(dest)
        self.assertTrue(ok, errors)

    def test_restore_invalid_backup_does_not_create_target(self):
        bad = os.path.join(self.dir, "bad.db")
        with open(bad, "wb") as handle:
            handle.write(b"not a database")
        target = os.path.join(self.dir, "out.db")
        with self.assertRaises(ValueError):
            backup.restore_backup(bad, target_path=target)
        # An invalid backup must never create or modify the restore target.
        self.assertFalse(os.path.exists(target))


if __name__ == "__main__":
    unittest.main()