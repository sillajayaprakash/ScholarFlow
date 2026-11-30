"""Focused tests for read-only database classification (M1).

Every database is created inside a unique temporary directory. No project,
production, or shared database path is used.
"""

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import db.init_db as init_db
from db import backup, migrations
from db import migrations as migration_utils
from db.schema import SCHEMA_STATEMENTS


class MigrationClassificationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="scholarflow_migrations_")
        self.db_path = os.path.join(self._tmp.name, "classify.db")

    def tearDown(self):
        self._tmp.cleanup()

    def _connect(self):
        return sqlite3.connect(self.db_path)

    def _create(self, statements):
        conn = self._connect()
        try:
            for statement in statements:
                conn.execute(statement)
            conn.commit()
        finally:
            conn.close()

    def _create_baseline(self):
        self._create(SCHEMA_STATEMENTS)

    def _set_version(self, version):
        conn = self._connect()
        try:
            conn.execute(f"PRAGMA user_version = {int(version)};")
            conn.commit()
        finally:
            conn.close()

    def _classify(self):
        conn = self._connect()
        try:
            return migrations.classify_database(conn)
        finally:
            conn.close()

    def test_fresh_database(self):
        self._create([])
        self.assertEqual(self._classify(), migrations.FRESH)

    def test_complete_legacy_database(self):
        self._create_baseline()
        self.assertEqual(self._classify(), migrations.LEGACY)

    def test_partial_legacy_with_papers(self):
        self._create(SCHEMA_STATEMENTS[:1])
        self.assertEqual(self._classify(), migrations.PARTIAL_LEGACY)

    def test_partial_legacy_without_papers(self):
        self._create([SCHEMA_STATEMENTS[1]])
        self.assertEqual(self._classify(), migrations.PARTIAL_LEGACY_UNSAFE)

    def test_incompatible_recognized_schema(self):
        self._create(["CREATE TABLE papers (id INTEGER PRIMARY KEY);"])
        self.assertEqual(self._classify(), migrations.INCOMPATIBLE)

    def test_unrelated_tables(self):
        self._create(["CREATE TABLE unrelated (id INTEGER PRIMARY KEY);"])
        self.assertEqual(self._classify(), migrations.UNRELATED)

    def test_current_valid(self):
        self._create_baseline()
        self._set_version(migrations.APP_SCHEMA_VERSION)
        self.assertEqual(self._classify(), migrations.CURRENT_VALID)

    def test_current_invalid_missing_column(self):
        self._create_baseline()
        conn = self._connect()
        try:
            conn.execute("ALTER TABLE papers DROP COLUMN pdf_url;")
            conn.commit()
        finally:
            conn.close()
        self._set_version(migrations.APP_SCHEMA_VERSION)
        self.assertEqual(self._classify(), migrations.CURRENT_INVALID)

    def test_future_version(self):
        self._create_baseline()
        self._set_version(migrations.APP_SCHEMA_VERSION + 1)
        self.assertEqual(self._classify(), migrations.FUTURE)

    def test_legacy_invalid_data(self):
        self._create_baseline()
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO analyses (paper_id, summary, methodology, "
                "key_findings, limitations, model_name) VALUES "
                "(9999, 's', 'm', 'k', 'l', 'model');"
            )
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(self._classify(), migrations.LEGACY_INVALID_DATA)

    def test_classification_is_read_only(self):
        self._create(SCHEMA_STATEMENTS[:1])
        conn = self._connect()
        try:
            before = conn.execute(
                "SELECT type, name FROM sqlite_master ORDER BY type, name;"
            ).fetchall()
            version_before = migrations.read_user_version(conn)
            migrations.classify_database(conn)
            after = conn.execute(
                "SELECT type, name FROM sqlite_master ORDER BY type, name;"
            ).fetchall()
            self.assertEqual(before, after)
            self.assertEqual(version_before, migrations.read_user_version(conn))
        finally:
            conn.close()

    def test_corrupt_file_raises(self):
        with open(self.db_path, "wb") as handle:
            handle.write(b"not a sqlite database")
        conn = self._connect()
        try:
            with self.assertRaises(migrations.SchemaInspectionError):
                migrations.classify_database(conn)
        finally:
            conn.close()


class VersionTransitionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="scholarflow_version_")
        self.db_path = os.path.join(self._tmp.name, "version.db")
        self.conn = sqlite3.connect(self.db_path, isolation_level=None)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def _version(self):
        return migrations.read_user_version(self.conn)

    def test_zero_to_one_succeeds(self):
        migrations.set_version(self.conn, 1)
        self.assertEqual(self._version(), 1)

    def test_one_to_two_succeeds(self):
        migrations.set_version(self.conn, 1)
        migrations.set_version(self.conn, 2)
        self.assertEqual(self._version(), 2)

    def test_two_to_three_succeeds(self):
        migrations.set_version(self.conn, 1)
        migrations.set_version(self.conn, 2)
        migrations.set_version(self.conn, 3)
        self.assertEqual(self._version(), 3)

    def test_same_version_rejected(self):
        migrations.set_version(self.conn, 1)
        with self.assertRaises(migrations.VersionTransitionError):
            migrations.set_version(self.conn, 1)
        self.assertEqual(self._version(), 1)

    def test_downgrade_rejected(self):
        migrations.set_version(self.conn, 1)
        migrations.set_version(self.conn, 2)
        with self.assertRaises(migrations.VersionTransitionError):
            migrations.set_version(self.conn, 1)
        self.assertEqual(self._version(), 2)

    def test_skipped_version_rejected(self):
        with self.assertRaises(migrations.VersionTransitionError):
            migrations.set_version(self.conn, 3)
        self.assertEqual(self._version(), 0)

    def test_zero_to_two_rejected(self):
        with self.assertRaises(migrations.VersionTransitionError):
            migrations.set_version(self.conn, 2)
        self.assertEqual(self._version(), 0)

    def test_negative_version_rejected(self):
        with self.assertRaises(migrations.VersionTransitionError):
            migrations.set_version(self.conn, -1)
        self.assertEqual(self._version(), 0)

    def test_boolean_rejected(self):
        with self.assertRaises(migrations.VersionTransitionError):
            migrations.set_version(self.conn, True)
        self.assertEqual(self._version(), 0)

    def test_non_integer_rejected(self):
        with self.assertRaises(migrations.VersionTransitionError):
            migrations.set_version(self.conn, "1")
        self.assertEqual(self._version(), 0)

    def test_setter_does_not_commit(self):
        self.conn.execute("BEGIN IMMEDIATE;")
        self.conn.execute("CREATE TABLE probe (id INTEGER);")
        migrations.set_version(self.conn, 1)
        self.conn.rollback()
        tables = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table';"
        ).fetchall()
        self.assertEqual(tables, [])
        self.assertEqual(self._version(), 0)


class _RollbackFailingConnection:
    """Delegating proxy that fails ROLLBACK to exercise cleanup reporting."""

    def __init__(self, connection):
        self._connection = connection

    def execute(self, sql, *args):
        if sql.strip().upper().startswith("ROLLBACK"):
            raise sqlite3.DatabaseError("injected rollback failure")
        return self._connection.execute(sql, *args)

    @property
    def in_transaction(self):
        return self._connection.in_transaction

    @property
    def isolation_level(self):
        return self._connection.isolation_level

    @isolation_level.setter
    def isolation_level(self, value):
        self._connection.isolation_level = value


class FreshInitializationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="scholarflow_fresh_")
        self.db_path = os.path.join(self._tmp.name, "fresh.db")
        self.conn = sqlite3.connect(self.db_path, isolation_level=None)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def _init(self):
        return init_db.initialize_fresh_database(self.conn)

    def _snapshot(self):
        schema = self.conn.execute(
            "SELECT type, name FROM sqlite_master ORDER BY type, name;"
        ).fetchall()
        return schema, migrations.read_user_version(self.conn)

    def test_fresh_initialization_succeeds(self):
        self.assertEqual(self._init(), migrations.CURRENT_VALID)

    def test_expected_tables_and_indexes(self):
        self._init()
        tables = {
            row[0]
            for row in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%';"
            ).fetchall()
        }
        indexes = {
            row[0]
            for row in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' "
                "AND name NOT LIKE 'sqlite_%';"
            ).fetchall()
        }
        self.assertEqual(len(tables), 5)
        self.assertEqual(len(indexes), 8)

    def test_version_is_baseline(self):
        self._init()
        self.assertEqual(migrations.read_user_version(self.conn), migrations.BASELINE_VERSION)

    def test_classifier_reports_current_valid(self):
        self._init()
        self.assertEqual(migrations.classify_database(self.conn), migrations.CURRENT_VALID)

    def test_second_invocation_refused(self):
        self._init()
        before = self._snapshot()
        with self.assertRaises(init_db.FreshInitializationError):
            self._init()
        self.assertEqual(self._snapshot(), before)

    def test_version_failure_rolls_back_schema(self):
        with mock.patch.object(init_db, "set_version", side_effect=RuntimeError("boom")):
            with self.assertRaises(init_db.FreshInitializationError):
                self._init()
        self.assertEqual(self._snapshot()[0], [])
        self.assertEqual(migrations.read_user_version(self.conn), 0)

    def test_schema_failure_rolls_back_partial_ddl(self):
        real_apply = init_db.apply_schema

        def failing_apply(conn):
            conn.execute("CREATE TABLE partial (id INTEGER);")
            raise RuntimeError("ddl boom")

        with mock.patch.object(init_db, "apply_schema", side_effect=failing_apply):
            with self.assertRaises(init_db.FreshInitializationError):
                self._init()
        self.assertEqual(self._snapshot()[0], [])
        self.assertEqual(migrations.read_user_version(self.conn), 0)

    def test_version_zero_non_fresh_refused(self):
        self.conn.execute("CREATE TABLE unrelated (id INTEGER);")
        before = self._snapshot()
        with self.assertRaises(init_db.FreshInitializationError):
            self._init()
        self.assertEqual(self._snapshot(), before)

    def test_version_one_refused(self):
        self.conn.execute("PRAGMA user_version = 1;")
        before = self._snapshot()
        with self.assertRaises(init_db.FreshInitializationError):
            self._init()
        self.assertEqual(self._snapshot(), before)

    def test_future_version_refused(self):
        self.conn.execute(f"PRAGMA user_version = {migrations.APP_SCHEMA_VERSION + 1};")
        before = self._snapshot()
        with self.assertRaises(init_db.FreshInitializationError):
            self._init()
        self.assertEqual(self._snapshot(), before)

    def test_incompatible_refused(self):
        self.conn.execute("CREATE TABLE papers (id INTEGER PRIMARY KEY);")
        before = self._snapshot()
        with self.assertRaises(init_db.FreshInitializationError):
            self._init()
        self.assertEqual(self._snapshot(), before)

    def test_no_transaction_leakage(self):
        self._init()
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(migrations.classify_database(self.conn), migrations.CURRENT_VALID)

    def test_isolation_level_restored_on_success(self):
        self.conn.isolation_level = ""
        self._init()
        self.assertEqual(self.conn.isolation_level, "")

    def test_isolation_level_restored_on_failure(self):
        self.conn.isolation_level = ""
        with mock.patch.object(init_db, "set_version", side_effect=RuntimeError("boom")):
            with self.assertRaises(init_db.FreshInitializationError):
                self._init()
        self.assertEqual(self.conn.isolation_level, "")

    def test_connection_open_after_success(self):
        self._init()
        self.assertEqual(self.conn.execute("SELECT 1;").fetchone()[0], 1)

    def test_connection_open_after_failure(self):
        with mock.patch.object(init_db, "set_version", side_effect=RuntimeError("boom")):
            with self.assertRaises(init_db.FreshInitializationError):
                self._init()
        self.assertEqual(self.conn.execute("SELECT 1;").fetchone()[0], 1)

    def test_rollback_failure_reported(self):
        proxy = _RollbackFailingConnection(self.conn)
        with mock.patch.object(init_db, "set_version", side_effect=RuntimeError("boom")):
            with self.assertRaises(init_db.FreshInitializationError) as ctx:
                init_db.initialize_fresh_database(proxy)
        self.assertIn("could not be guaranteed", str(ctx.exception))
        self.conn.rollback()


class LegacyAdoptionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="scholarflow_adopt_")
        self.db_path = os.path.join(self._tmp.name, "legacy.db")
        self.backup_dir = os.path.join(self._tmp.name, "backups")
        self.conn = sqlite3.connect(self.db_path, isolation_level=None)
        for statement in SCHEMA_STATEMENTS:
            self.conn.execute(statement)
        self.conn.execute(
            "INSERT INTO papers (arxiv_id, title, authors, abstract) "
            "VALUES ('1234.5678', 'Title', 'Author', 'Abstract');"
        )
        self.conn.commit()
        self.conn.close()
        self.conn = sqlite3.connect(self.db_path, isolation_level=None)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def _adopt(self):
        return init_db.adopt_legacy_database(self.conn, backup_dir=self.backup_dir)

    def _version(self):
        return migrations.read_user_version(self.conn)

    def _backups(self):
        if not os.path.isdir(self.backup_dir):
            return []
        return sorted(os.listdir(self.backup_dir))

    def test_adoption_succeeds(self):
        self.assertEqual(self._adopt(), migrations.CURRENT_VALID)
        self.assertEqual(self._version(), migrations.BASELINE_VERSION)

    def test_data_preserved(self):
        self._adopt()
        row = self.conn.execute(
            "SELECT arxiv_id, title FROM papers;"
        ).fetchone()
        self.assertEqual(row[0], "1234.5678")
        self.assertEqual(row[1], "Title")

    def test_verified_backup_created(self):
        self._adopt()
        backups = self._backups()
        self.assertEqual(len(backups), 1)
        ok, errors = backup.verify_backup(os.path.join(self.backup_dir, backups[0]))
        self.assertTrue(ok, errors)

    def test_existing_destination_not_overwritten(self):
        existing = os.path.join(self.backup_dir, "existing.db")
        os.makedirs(self.backup_dir, exist_ok=True)
        with open(existing, "wb") as handle:
            handle.write(b"user backup data")
        with mock.patch.object(init_db, "_reserve_backup_path", return_value=existing):
            with self.assertRaises(init_db.LegacyAdoptionError):
                self._adopt()
        with open(existing, "rb") as handle:
            self.assertEqual(handle.read(), b"user backup data")
        self.assertEqual(self._version(), 0)

    def test_backup_creation_failure_prevents_adoption(self):
        with mock.patch.object(
            init_db, "_backup_to_reserved_path", side_effect=OSError("disk full")
        ):
            with self.assertRaises(init_db.LegacyAdoptionError):
                self._adopt()
        self.assertEqual(self._version(), 0)
        self.assertEqual(self._backups(), [])

    def test_backup_verification_failure_prevents_adoption(self):
        with mock.patch.object(
            init_db.backup_utils, "verify_backup", return_value=(False, ["bad"])
        ):
            with self.assertRaises(init_db.LegacyAdoptionError):
                self._adopt()
        self.assertEqual(self._version(), 0)

    def test_fresh_refused(self):
        fresh_path = os.path.join(self._tmp.name, "fresh.db")
        conn = sqlite3.connect(fresh_path, isolation_level=None)
        try:
            with self.assertRaises(init_db.LegacyAdoptionError):
                init_db.adopt_legacy_database(conn, backup_dir=self.backup_dir)
        finally:
            conn.close()
        self.assertEqual(self._backups(), [])

    def test_partial_legacy_refused(self):
        path = os.path.join(self._tmp.name, "partial.db")
        conn = sqlite3.connect(path, isolation_level=None)
        try:
            for statement in SCHEMA_STATEMENTS[:1]:
                conn.execute(statement)
            with self.assertRaises(init_db.LegacyAdoptionError):
                init_db.adopt_legacy_database(conn, backup_dir=self.backup_dir)
        finally:
            conn.close()

    def test_unsafe_partial_refused(self):
        path = os.path.join(self._tmp.name, "unsafe.db")
        conn = sqlite3.connect(path, isolation_level=None)
        try:
            conn.execute(SCHEMA_STATEMENTS[1])
            with self.assertRaises(init_db.LegacyAdoptionError):
                init_db.adopt_legacy_database(conn, backup_dir=self.backup_dir)
        finally:
            conn.close()

    def test_invalid_foreign_key_refused(self):
        self.conn.execute(
            "INSERT INTO analyses (paper_id, summary, methodology, key_findings, "
            "limitations, model_name) VALUES (9999, 's', 'm', 'k', 'l', 'model');"
        )
        self.conn.commit()
        with self.assertRaises(init_db.LegacyAdoptionError):
            self._adopt()
        self.assertEqual(self._version(), 0)

    def test_unrelated_refused(self):
        path = os.path.join(self._tmp.name, "unrelated.db")
        conn = sqlite3.connect(path, isolation_level=None)
        try:
            conn.execute("CREATE TABLE other (id INTEGER);")
            with self.assertRaises(init_db.LegacyAdoptionError):
                init_db.adopt_legacy_database(conn, backup_dir=self.backup_dir)
        finally:
            conn.close()

    def test_incompatible_refused(self):
        path = os.path.join(self._tmp.name, "incompatible.db")
        conn = sqlite3.connect(path, isolation_level=None)
        try:
            conn.execute("CREATE TABLE papers (id INTEGER PRIMARY KEY);")
            with self.assertRaises(init_db.LegacyAdoptionError):
                init_db.adopt_legacy_database(conn, backup_dir=self.backup_dir)
        finally:
            conn.close()

    def test_current_version_refused(self):
        migrations.set_version(self.conn, 1)
        with self.assertRaises(init_db.LegacyAdoptionError):
            self._adopt()
        self.assertEqual(self._backups(), [])

    def test_future_version_refused(self):
        self.conn.execute(f"PRAGMA user_version = {migrations.APP_SCHEMA_VERSION + 1};")
        with self.assertRaises(init_db.LegacyAdoptionError):
            self._adopt()
        self.assertEqual(self._backups(), [])

    def test_adoption_failure_rolls_back(self):
        with mock.patch.object(init_db, "set_version", side_effect=RuntimeError("boom")):
            with self.assertRaises(init_db.LegacyAdoptionError):
                self._adopt()
        self.assertEqual(self._version(), 0)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM papers;").fetchone()[0], 1
        )
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.conn.isolation_level, None)
        self.assertEqual(self.conn.execute("SELECT 1;").fetchone()[0], 1)


class MigrationRunnerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="scholarflow_runner_")
        self.db_path = os.path.join(self._tmp.name, "runner.db")
        self.backup_dir = os.path.join(self._tmp.name, "backups")
        self.conn = sqlite3.connect(self.db_path, isolation_level=None)
        init_db.initialize_fresh_database(self.conn)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def _run(self):
        return init_db.run_migrations(self.conn, backup_dir=self.backup_dir)

    def _backups(self):
        if not os.path.isdir(self.backup_dir):
            return []
        return sorted(os.listdir(self.backup_dir))

    def test_up_to_date_returns_without_backup(self):
        self.assertEqual(self._run(), 2)
        backups_after_first = self._backups()
        self.assertEqual(len(backups_after_first), 1)
        self.assertEqual(self._run(), 2)
        self.assertEqual(self._backups(), backups_after_first)

    def test_valid_migration_executes(self):
        def add_probe(conn):
            conn.execute("CREATE TABLE migration_probe (id INTEGER);")

        with mock.patch.object(migration_utils, "APP_SCHEMA_VERSION", 2), mock.patch.object(
            migration_utils, "MIGRATIONS", ((2, "probe", add_probe),)
        ):
            self.assertEqual(self._run(), 2)
        self.assertEqual(migrations.read_user_version(self.conn), 2)
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE name='migration_probe';"
            ).fetchone()[0],
            1,
        )

    def test_multiple_steps_in_order(self):
        order = []

        def first(conn):
            order.append(1)
            conn.execute("CREATE TABLE step_one (id INTEGER);")

        def second(conn):
            order.append(2)
            conn.execute("CREATE TABLE step_two (id INTEGER);")

        with mock.patch.object(migration_utils, "APP_SCHEMA_VERSION", 3), mock.patch.object(
            migration_utils, "MIGRATIONS", ((2, "one", first), (3, "two", second))
        ):
            self.assertEqual(self._run(), 3)
        self.assertEqual(order, [1, 2])
        self.assertEqual(migrations.read_user_version(self.conn), 3)

    def test_registry_gap_rejected(self):
        with mock.patch.object(migration_utils, "APP_SCHEMA_VERSION", 3), mock.patch.object(
            migration_utils, "MIGRATIONS", ((3, "three", lambda conn: None),)
        ):
            with self.assertRaises(migrations.RegistryError):
                self._run()
        self.assertEqual(migrations.read_user_version(self.conn), 1)

    def test_duplicate_registry_rejected(self):
        with mock.patch.object(migration_utils, "APP_SCHEMA_VERSION", 3), mock.patch.object(
            migration_utils,
            "MIGRATIONS",
            ((2, "a", lambda conn: None), (2, "b", lambda conn: None)),
        ):
            with self.assertRaises(migrations.RegistryError):
                self._run()

    def test_invalid_entry_rejected(self):
        with mock.patch.object(migration_utils, "APP_SCHEMA_VERSION", 2), mock.patch.object(
            migration_utils, "MIGRATIONS", ((2,),)
        ):
            with self.assertRaises(migrations.RegistryError):
                self._run()

    def test_operation_failure_rolls_back(self):
        def failing(conn):
            conn.execute("CREATE TABLE should_vanish (id INTEGER);")
            raise RuntimeError("operation boom")

        with mock.patch.object(migration_utils, "APP_SCHEMA_VERSION", 2), mock.patch.object(
            migration_utils, "MIGRATIONS", ((2, "bad", failing),)
        ):
            with self.assertRaises(init_db.MigrationError):
                self._run()
        self.assertEqual(migrations.read_user_version(self.conn), 1)
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE name='should_vanish';"
            ).fetchone()[0],
            0,
        )

    def test_version_assignment_failure_rolls_back(self):
        def add_probe(conn):
            conn.execute("CREATE TABLE probe_two (id INTEGER);")

        with mock.patch.object(migration_utils, "APP_SCHEMA_VERSION", 2), mock.patch.object(
            migration_utils, "MIGRATIONS", ((2, "probe", add_probe),)
        ), mock.patch.object(init_db, "set_version", side_effect=RuntimeError("boom")):
            with self.assertRaises(init_db.MigrationError):
                self._run()
        self.assertEqual(migrations.read_user_version(self.conn), 1)

    def test_post_migration_validation_failure_rolls_back(self):
        def breaking(conn):
            conn.execute("ALTER TABLE papers DROP COLUMN pdf_url;")

        with mock.patch.object(migration_utils, "APP_SCHEMA_VERSION", 2), mock.patch.object(
            migration_utils, "MIGRATIONS", ((2, "break", breaking),)
        ):
            with self.assertRaises(init_db.MigrationError):
                self._run()
        self.assertEqual(migrations.read_user_version(self.conn), 1)
        self.assertTrue(migrations.schema_is_complete(self.conn))

    def test_future_version_refused(self):
        self.conn.execute("PRAGMA user_version = 5;")
        before = self.conn.execute(
            "SELECT type, name FROM sqlite_master ORDER BY type, name;"
        ).fetchall()
        with self.assertRaises(init_db.MigrationError):
            self._run()
        self.assertEqual(
            self.conn.execute(
                "SELECT type, name FROM sqlite_master ORDER BY type, name;"
            ).fetchall(),
            before,
        )

    def test_incompatible_refused(self):
        path = os.path.join(self._tmp.name, "bad.db")
        conn = sqlite3.connect(path, isolation_level=None)
        try:
            conn.execute("CREATE TABLE papers (id INTEGER PRIMARY KEY);")
            with self.assertRaises(init_db.MigrationError):
                init_db.run_migrations(conn, backup_dir=self.backup_dir)
        finally:
            conn.close()

    def test_unadopted_legacy_refused(self):
        path = os.path.join(self._tmp.name, "legacy.db")
        conn = sqlite3.connect(path, isolation_level=None)
        try:
            for statement in SCHEMA_STATEMENTS:
                conn.execute(statement)
            with self.assertRaises(init_db.MigrationError):
                init_db.run_migrations(conn, backup_dir=self.backup_dir)
        finally:
            conn.close()
        self.assertEqual(self._backups(), [])

    def test_fresh_refused(self):
        path = os.path.join(self._tmp.name, "fresh.db")
        conn = sqlite3.connect(path, isolation_level=None)
        try:
            with self.assertRaises(init_db.MigrationError):
                init_db.run_migrations(conn, backup_dir=self.backup_dir)
        finally:
            conn.close()

    def test_backup_failure_prevents_migration(self):
        with mock.patch.object(migration_utils, "APP_SCHEMA_VERSION", 2), mock.patch.object(
            migration_utils, "MIGRATIONS", ((2, "x", lambda conn: None),)
        ), mock.patch.object(
            init_db, "_backup_to_reserved_path", side_effect=OSError("disk full")
        ):
            with self.assertRaises(init_db.MigrationError):
                self._run()
        self.assertEqual(migrations.read_user_version(self.conn), 1)

    def test_backup_verification_failure_prevents_migration(self):
        with mock.patch.object(migration_utils, "APP_SCHEMA_VERSION", 2), mock.patch.object(
            migration_utils, "MIGRATIONS", ((2, "x", lambda conn: None),)
        ), mock.patch.object(
            init_db.backup_utils, "verify_backup", return_value=(False, ["bad"])
        ):
            with self.assertRaises(init_db.MigrationError):
                self._run()
        self.assertEqual(migrations.read_user_version(self.conn), 1)

    def test_connection_state_after_success_and_failure(self):
        with mock.patch.object(migration_utils, "APP_SCHEMA_VERSION", 2), mock.patch.object(
            migration_utils, "MIGRATIONS", ((2, "x", lambda conn: None),)
        ):
            self._run()
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.conn.isolation_level, None)
        self.assertEqual(self.conn.execute("SELECT 1;").fetchone()[0], 1)

        def failing(conn):
            raise RuntimeError("boom")

        with mock.patch.object(migration_utils, "APP_SCHEMA_VERSION", 3), mock.patch.object(
            migration_utils,
            "MIGRATIONS",
            ((2, "x", lambda conn: None), (3, "bad", failing)),
        ):
            with self.assertRaises(init_db.MigrationError):
                self._run()
        self.assertEqual(migrations.read_user_version(self.conn), 2)


class AutonomousSettingsMigrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="scholarflow_autonomous_")
        self.db_path = os.path.join(self._tmp.name, "autonomous.db")
        self.backup_dir = os.path.join(self._tmp.name, "backups")
        self.conn = sqlite3.connect(self.db_path, isolation_level=None)
        init_db.initialize_fresh_database(self.conn)
        self.conn.execute(
            "INSERT INTO papers (arxiv_id, title, authors, abstract) "
            "VALUES ('1234.5678', 'Title', 'Author', 'Abstract');"
        )
        self.conn.execute(
            "INSERT INTO analyses (paper_id, summary, methodology, key_findings, "
            "limitations, model_name) VALUES (1, 's', 'm', 'k', 'l', 'model');"
        )
        self.conn.execute(
            "INSERT INTO reading_plans (paper_id, scheduled_date) "
            "VALUES (1, '2026-01-01');"
        )
        self.conn.execute(
            "INSERT INTO weekly_briefs (week_start, week_end, content) "
            "VALUES ('2026-01-01', '2026-01-07', 'c');"
        )
        self.conn.execute(
            "INSERT INTO agent_logs (run_id, event_type, tool_name, message, status) "
            "VALUES ('r', 'search', 't', 'm', 'success');"
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def _run(self):
        return init_db.run_migrations(self.conn, backup_dir=self.backup_dir)

    def _backups(self):
        if not os.path.isdir(self.backup_dir):
            return []
        return sorted(os.listdir(self.backup_dir))

    def _counts(self):
        return {
            table: self.conn.execute(f'SELECT COUNT(*) FROM "{table}";').fetchone()[0]
            for table in migration_utils.TABLE_NAMES
        }

    def _settings(self):
        return self.conn.execute(
            "SELECT id, enabled, topic, frequency_seconds, next_run_at, "
            "last_run_at, last_outcome, status FROM autonomous_settings;"
        ).fetchall()

    def test_v1_to_v2_succeeds(self):
        self.assertEqual(migrations.read_user_version(self.conn), 1)
        self.assertEqual(self._run(), 2)
        self.assertEqual(migrations.read_user_version(self.conn), 2)
        self.assertEqual(
            migrations.classify_database(self.conn), migrations.CURRENT_VALID
        )

    def test_table_exists(self):
        self._run()
        count = self.conn.execute(
            "SELECT COUNT(*) FROM sqlite_master "
            "WHERE type='table' AND name='autonomous_settings';"
        ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_exactly_one_singleton_row(self):
        self._run()
        rows = self._settings()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], 1)

    def test_defaults_disabled_and_conservative(self):
        self._run()
        row = self._settings()[0]
        self.assertEqual(row[1], 0)
        self.assertEqual(row[2], "")
        self.assertEqual(row[3], 3600)
        self.assertIsNone(row[4])
        self.assertIsNone(row[5])
        self.assertIsNone(row[6])
        self.assertEqual(row[7], "OFF")

    def test_existing_records_unchanged(self):
        before = self._counts()
        self._run()
        self.assertEqual(self._counts(), before)
        self.assertEqual(before["papers"], 1)
        self.assertEqual(
            self.conn.execute("SELECT title FROM papers;").fetchone()[0], "Title"
        )
        self.assertEqual(
            self.conn.execute("SELECT model_name FROM analyses;").fetchone()[0],
            "model",
        )
        self.assertEqual(
            self.conn.execute("SELECT status FROM agent_logs;").fetchone()[0],
            "success",
        )

    def test_backup_created_and_verified(self):
        self._run()
        backups = self._backups()
        self.assertEqual(len(backups), 1)
        ok, errors = backup.verify_backup(os.path.join(self.backup_dir, backups[0]))
        self.assertTrue(ok, errors)

    def test_second_run_is_idempotent(self):
        self._run()
        backups = self._backups()
        self.assertEqual(self._run(), 2)
        self.assertEqual(len(self._settings()), 1)
        self.assertEqual(self._backups(), backups)

    def test_failure_rolls_back_to_v1(self):
        before = self._counts()

        def failing(conn):
            conn.execute("CREATE TABLE autonomous_partial (id INTEGER);")
            raise RuntimeError("migration boom")

        with mock.patch.object(
            migration_utils, "APP_SCHEMA_VERSION", 2
        ), mock.patch.object(
            migration_utils, "MIGRATIONS", ((2, "bad", failing),)
        ):
            with self.assertRaises(init_db.MigrationError):
                self._run()
        self.assertEqual(migrations.read_user_version(self.conn), 1)
        self.assertEqual(self._counts(), before)
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM sqlite_master "
                "WHERE name='autonomous_settings';"
            ).fetchone()[0],
            0,
        )
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE name='autonomous_partial';"
            ).fetchone()[0],
            0,
        )

    def test_all_paths_inside_temp_directory(self):
        self.assertTrue(os.path.abspath(self.db_path).startswith(self._tmp.name))
        self._run()
        for name in self._backups():
            self.assertTrue(
                os.path.abspath(os.path.join(self.backup_dir, name)).startswith(
                    self._tmp.name
                )
            )


class ImportSideEffectTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="scholarflow_import_")
        self.repo_root = os.path.abspath(
            os.path.join(os.path.dirname(__file__), "..")
        )

    def tearDown(self):
        self._tmp.cleanup()

    def _import_in_subprocess(self, module, db_name="import.db"):
        db_path = os.path.join(self._tmp.name, db_name)
        env = dict(os.environ)
        env["PYTHONPATH"] = self.repo_root
        env["DATABASE_PATH"] = db_path
        env["SCHOLARFLOW_STATE_PATH"] = os.path.join(self._tmp.name, "stop.flag")
        result = subprocess.run(
            [sys.executable, "-c", f"import {module}"],
            cwd=self._tmp.name,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return db_path

    def test_schema_import_has_no_side_effect(self):
        db_path = self._import_in_subprocess("db.schema")
        self.assertFalse(os.path.exists(db_path))

    def test_migrations_import_has_no_side_effect(self):
        db_path = self._import_in_subprocess("db.migrations")
        self.assertFalse(os.path.exists(db_path))

    def test_init_db_import_has_no_side_effect(self):
        db_path = self._import_in_subprocess("db.init_db")
        self.assertFalse(os.path.exists(db_path))

    def test_repository_import_has_no_side_effect(self):
        db_path = self._import_in_subprocess("db.repository")
        self.assertFalse(os.path.exists(db_path))

    def test_server_import_has_no_side_effect(self):
        db_path = self._import_in_subprocess("server")
        self.assertFalse(os.path.exists(db_path))

    def test_repeated_import_has_no_side_effect(self):
        db_path = os.path.join(self._tmp.name, "repeat.db")
        env = dict(os.environ)
        env["PYTHONPATH"] = self.repo_root
        env["DATABASE_PATH"] = db_path
        env["SCHOLARFLOW_STATE_PATH"] = os.path.join(self._tmp.name, "stop.flag")
        code = (
            "import importlib, db.init_db;"
            "importlib.reload(db.init_db);"
            "importlib.reload(db.init_db)"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=self._tmp.name,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.exists(db_path))

    def test_explicit_lifecycle_initialization_works(self):
        db_path = os.path.join(self._tmp.name, "explicit.db")
        conn = sqlite3.connect(db_path, isolation_level=None)
        try:
            init_db.initialize_fresh_database(conn)
            self.assertEqual(
                migrations.classify_database(conn), migrations.CURRENT_VALID
            )
        finally:
            conn.close()


class BackupVerificationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="scholarflow_verify_")
        self.db_path = os.path.join(self._tmp.name, "source.db")
        self.backup_dir = os.path.join(self._tmp.name, "backups")
        conn = sqlite3.connect(self.db_path, isolation_level=None)
        try:
            for statement in SCHEMA_STATEMENTS:
                conn.execute(statement)
            conn.execute(
                "INSERT INTO papers (arxiv_id, title, authors, abstract) "
                "VALUES ('1', 'T', 'A', 'X');"
            )
            conn.execute(
                "INSERT INTO analyses (paper_id, summary, methodology, key_findings, "
                "limitations, model_name) VALUES (1, 's', 'm', 'k', 'l', 'model');"
            )
            conn.execute(
                "INSERT INTO reading_plans (paper_id, scheduled_date) VALUES (1, '2026-01-01');"
            )
            conn.execute(
                "INSERT INTO weekly_briefs (week_start, week_end, content) "
                "VALUES ('2026-01-01', '2026-01-07', 'c');"
            )
            conn.execute(
                "INSERT INTO agent_logs (run_id, event_type, tool_name, message, status) "
                "VALUES ('r', 'search', 't', 'm', 'success');"
            )
        finally:
            conn.close()
        self.conn = sqlite3.connect(self.db_path, isolation_level=None)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def _make_backup(self):
        os.makedirs(self.backup_dir, exist_ok=True)
        self._counter = getattr(self, "_counter", 0) + 1
        path = os.path.join(self.backup_dir, f"backup-{self._counter}.db")
        backup.backup_database(dest_path=path, db_path=self.db_path)
        return path

    def _alter_backup(self, path, statement):
        conn = sqlite3.connect(path)
        try:
            conn.execute(statement)
            conn.commit()
        finally:
            conn.close()

    def test_all_five_counts_verified(self):
        path = self._make_backup()
        init_db._verify_backup_contents(path, self.conn)

    def test_mismatch_in_non_papers_tables_detected(self):
        cases = {
            "analyses": "INSERT INTO analyses (paper_id, summary, methodology, "
            "key_findings, limitations, model_name) VALUES (1, 's', 'm', 'k', 'l', 'm');",
            "reading_plans": "INSERT INTO reading_plans (paper_id, scheduled_date) "
            "VALUES (1, '2026-02-02');",
            "weekly_briefs": "INSERT INTO weekly_briefs (week_start, week_end, content) "
            "VALUES ('2026-02-02', '2026-02-08', 'c');",
            "agent_logs": "INSERT INTO agent_logs (run_id, event_type, tool_name, "
            "message, status) VALUES ('r2', 'search', 't', 'm', 'success');",
        }
        for table, statement in cases.items():
            with self.subTest(table=table):
                path = self._make_backup()
                self._alter_backup(path, statement)
                with self.assertRaises(init_db.LegacyAdoptionError) as ctx:
                    init_db._verify_backup_contents(path, self.conn)
                self.assertIn(table, str(ctx.exception))

    def test_missing_table_fails(self):
        path = self._make_backup()
        self._alter_backup(path, "DROP TABLE agent_logs;")
        with self.assertRaises(init_db.LegacyAdoptionError):
            init_db._verify_backup_contents(path, self.conn)

    def test_integrity_failure_still_detected(self):
        path = self._make_backup()
        with open(path, "wb") as handle:
            handle.write(b"corrupt")
        with self.assertRaises(init_db.LegacyAdoptionError):
            init_db._verify_backup_contents(path, self.conn)

    def test_source_not_modified(self):
        path = self._make_backup()
        before = {
            table: self.conn.execute(f'SELECT COUNT(*) FROM "{table}";').fetchone()[0]
            for table in migration_utils.TABLE_NAMES
        }
        init_db._verify_backup_contents(path, self.conn)
        after = {
            table: self.conn.execute(f'SELECT COUNT(*) FROM "{table}";').fetchone()[0]
            for table in migration_utils.TABLE_NAMES
        }
        self.assertEqual(before, after)
        self.assertEqual(before["papers"], 1)


class RegistryValidationTests(unittest.TestCase):
    def test_empty_registry_valid_for_app_version_one(self):
        migrations.validate_registry([], 1)

    def test_registry_two_valid_for_app_version_two(self):
        migrations.validate_registry([(2, "second", lambda conn: None)], 2)

    def test_registry_two_three_valid_for_app_version_three(self):
        migrations.validate_registry(
            [(2, "second", lambda conn: None), (3, "third", lambda conn: None)], 3
        )

    def test_duplicate_versions_rejected(self):
        with self.assertRaises(migrations.RegistryError):
            migrations.validate_registry(
                [(2, "a", lambda conn: None), (2, "b", lambda conn: None)], 3
            )

    def test_gap_rejected(self):
        with self.assertRaises(migrations.RegistryError):
            migrations.validate_registry(
                [(2, "a", lambda conn: None), (4, "b", lambda conn: None)], 4
            )

    def test_unordered_rejected(self):
        with self.assertRaises(migrations.RegistryError):
            migrations.validate_registry(
                [(3, "b", lambda conn: None), (2, "a", lambda conn: None)], 3
            )

    def test_version_one_as_migration_rejected(self):
        with self.assertRaises(migrations.RegistryError):
            migrations.validate_registry([(1, "baseline", lambda conn: None)], 2)

    def test_beyond_app_version_rejected(self):
        with self.assertRaises(migrations.RegistryError):
            migrations.validate_registry([(2, "a", lambda conn: None)], 1)

    def test_boolean_version_rejected(self):
        with self.assertRaises(migrations.RegistryError):
            migrations.validate_registry([(True, "a", lambda conn: None)], 2)

    def test_non_integer_version_rejected(self):
        with self.assertRaises(migrations.RegistryError):
            migrations.validate_registry([("2", "a", lambda conn: None)], 2)

    def test_invalid_entry_structure_rejected(self):
        with self.assertRaises(migrations.RegistryError):
            migrations.validate_registry([(2,)], 2)
        with self.assertRaises(migrations.RegistryError):
            migrations.validate_registry([2], 2)


if __name__ == "__main__":
    unittest.main()