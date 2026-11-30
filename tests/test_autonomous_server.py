"""Focused, isolated tests for Stage A3 server integration.

Every database lives in a fresh temporary directory outside the repository.
Discovery is always faked, so no network, Gemini, arXiv, browser, or real
scheduler timing is used.
"""

import http.client
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

_TEMP_DIR = tempfile.mkdtemp(prefix="scholarflow_autonomous_server_")
os.environ["DATABASE_PATH"] = os.path.join(_TEMP_DIR, "server.db")
os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_TEMP_DIR, "stop.flag")
os.environ["SCHOLARFLOW_AUTH_MODE"] = "development"
os.environ.pop("SCHOLARFLOW_API_KEY", None)
os.environ.pop("SCHOLARFLOW_HOST", None)
os.environ.pop("SCHOLARFLOW_PORT", None)

import db.init_db as init_db  # noqa: E402
import server as sf  # noqa: E402
from agent.autonomous import AutonomousResearchLoop  # noqa: E402
from agent.controller import SafetyController  # noqa: E402
from db import backup, migrations  # noqa: E402
from db.connection import get_db_context  # noqa: E402
from db.schema import SCHEMA_STATEMENTS  # noqa: E402


class FakeOrchestrator:
    def __init__(self):
        self.calls = []

    def run_discovery_workflow(self, topic, categories=None, max_papers=5, session=None):
        self.calls.append({"topic": topic, "max_papers": max_papers})
        return None


class FakeLoop:
    def __init__(self, on_tick=None):
        self.ticks = 0
        self.on_tick = on_tick

    def tick(self):
        self.ticks += 1
        if self.on_tick is not None:
            self.on_tick()


def _wait_until(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()


class LifecycleMigrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="scholarflow_a3_lifecycle_")
        self.backup_dir = os.path.join(self._tmp.name, "backups")

    def tearDown(self):
        self._tmp.cleanup()

    def _path(self, name="lifecycle.db"):
        return os.path.join(self._tmp.name, name)

    def _lifecycle(self, path):
        return init_db.initialize_database_lifecycle(
            custom_path=path, backup_dir=self.backup_dir
        )

    def test_fresh_lifecycle_reaches_current_version(self):
        path = self._path()
        self.assertEqual(self._lifecycle(path), migrations.CURRENT_VALID)
        conn = init_db.create_connection(path)
        try:
            self.assertEqual(migrations.read_user_version(conn), migrations.APP_SCHEMA_VERSION)
            count = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master "
                "WHERE type='table' AND name='autonomous_settings';"
            ).fetchone()[0]
            self.assertEqual(count, 1)
        finally:
            conn.close()

    def test_fresh_lifecycle_has_singleton_defaults(self):
        path = self._path()
        self._lifecycle(path)
        conn = init_db.create_connection(path)
        try:
            row = conn.execute(
                "SELECT enabled, topic, frequency_seconds, status "
                "FROM autonomous_settings WHERE id = 1;"
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(tuple(row), (0, "", 3600, "OFF"))

    def test_legacy_lifecycle_adopts_and_migrates(self):
        path = self._path("legacy.db")
        conn = init_db.create_connection(path)
        try:
            for statement in SCHEMA_STATEMENTS:
                conn.execute(statement)
            conn.commit()
            self.assertEqual(migrations.classify_database(conn), migrations.LEGACY)
        finally:
            conn.close()
        self.assertEqual(self._lifecycle(path), migrations.CURRENT_VALID)
        conn = init_db.create_connection(path)
        try:
            self.assertEqual(migrations.read_user_version(conn), migrations.APP_SCHEMA_VERSION)
            count = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE name='autonomous_settings';"
            ).fetchone()[0]
            self.assertEqual(count, 1)
        finally:
            conn.close()

    def test_current_lifecycle_is_idempotent(self):
        path = self._path()
        self._lifecycle(path)
        self.assertEqual(self._lifecycle(path), migrations.CURRENT_VALID)
        conn = init_db.create_connection(path)
        try:
            self.assertEqual(migrations.read_user_version(conn), migrations.APP_SCHEMA_VERSION)
            rows = conn.execute(
                "SELECT COUNT(*) FROM autonomous_settings;"
            ).fetchone()[0]
            self.assertEqual(rows, 1)
        finally:
            conn.close()

    def test_invalid_database_refused(self):
        path = self._path("invalid.db")
        conn = init_db.create_connection(path)
        try:
            conn.execute("CREATE TABLE papers (id INTEGER PRIMARY KEY);")
            conn.commit()
            before = migrations.read_user_version(conn)
        finally:
            conn.close()
        with self.assertRaises(init_db.FreshInitializationError):
            self._lifecycle(path)
        conn = init_db.create_connection(path)
        try:
            self.assertEqual(migrations.read_user_version(conn), before)
        finally:
            conn.close()

    def test_migration_failure_rolls_back(self):
        path = self._path("rollback.db")

        def failing(conn):
            conn.execute("CREATE TABLE autonomous_partial (id INTEGER);")
            raise RuntimeError("boom")

        with mock.patch.object(
            migrations, "MIGRATIONS", ((2, "bad", failing),)
        ):
            with self.assertRaises(init_db.MigrationError):
                self._lifecycle(path)
        conn = init_db.create_connection(path)
        try:
            self.assertEqual(migrations.read_user_version(conn), migrations.BASELINE_VERSION)
            count = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master "
                "WHERE name IN ('autonomous_settings','autonomous_partial');"
            ).fetchone()[0]
            self.assertEqual(count, 0)
        finally:
            conn.close()

    def test_backup_created_and_verified(self):
        path = self._path()
        self._lifecycle(path)
        names = sorted(
            name for name in os.listdir(self.backup_dir) if name.endswith(".db")
        )
        self.assertEqual(len(names), 1)
        ok, errors = backup.verify_backup(os.path.join(self.backup_dir, names[0]))
        self.assertTrue(ok, errors)


class SchedulerTests(unittest.TestCase):
    def test_not_started_at_import(self):
        self.assertIsNone(sf.GLOBAL_AUTONOMOUS_SCHEDULER)
        loop = FakeLoop()
        scheduler = sf.AutonomousScheduler(loop, tick_seconds=0.02)
        self.assertFalse(scheduler.is_running)
        self.assertEqual(loop.ticks, 0)

    def test_duplicate_start_prevented(self):
        loop = FakeLoop()
        scheduler = sf.AutonomousScheduler(loop, tick_seconds=0.02)
        try:
            self.assertTrue(scheduler.start())
            self.assertFalse(scheduler.start())
        finally:
            scheduler.stop()

    def test_shutdown_signals_and_joins(self):
        loop = FakeLoop()
        scheduler = sf.AutonomousScheduler(loop, tick_seconds=0.02)
        scheduler.start()
        self.assertTrue(scheduler.is_running)
        self.assertTrue(scheduler.stop())
        self.assertFalse(scheduler.is_running)

    def test_ticks_until_stopped(self):
        loop = FakeLoop()
        scheduler = sf.AutonomousScheduler(loop, tick_seconds=0.02)
        scheduler.start()
        try:
            self.assertTrue(_wait_until(lambda: loop.ticks >= 2))
        finally:
            scheduler.stop()
        self.assertGreaterEqual(loop.ticks, 2)

    def test_tick_exception_does_not_terminate_scheduler(self):
        def boom():
            raise RuntimeError("tick boom")

        loop = FakeLoop(on_tick=boom)
        scheduler = sf.AutonomousScheduler(loop, tick_seconds=0.02)
        scheduler.start()
        try:
            self.assertTrue(_wait_until(lambda: loop.ticks >= 2))
            self.assertTrue(scheduler.is_running)
        finally:
            scheduler.stop()

    def test_disabled_loop_does_not_run_discovery_at_startup(self):
        path = os.path.join(_TEMP_DIR, "scheduler_disabled.db")
        init_db.initialize_database_lifecycle(
            custom_path=path, backup_dir=os.path.join(_TEMP_DIR, "scheduler_backups")
        )
        fake = FakeOrchestrator()
        loop = AutonomousResearchLoop(
            controller=SafetyController(),
            orchestrator=fake,
            db_path=path,
        )
        scheduler = sf.AutonomousScheduler(loop, tick_seconds=0.02)
        scheduler.start()
        try:
            self.assertTrue(_wait_until(lambda: loop is not None))
            time.sleep(0.1)
        finally:
            scheduler.stop()
        self.assertEqual(fake.calls, [])


class AutonomousApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db_path = os.path.join(_TEMP_DIR, "api.db")
        cls.backup_dir = os.path.join(_TEMP_DIR, "api_backups")
        os.environ["DATABASE_PATH"] = cls.db_path
        init_db.initialize_database_lifecycle(
            custom_path=cls.db_path, backup_dir=cls.backup_dir
        )
        cls.httpd = sf.ThreadingHTTPServer(
            ("127.0.0.1", 0), sf.ScholarFlowRequestHandler
        )
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        sf.GLOBAL_RATE_LIMITER = sf.RateLimiter(10 ** 9, 60.0)
        sf.GLOBAL_SAFETY_CONTROLLER.reset_stop(authorized=True)
        self.fake = FakeOrchestrator()
        sf.GLOBAL_AUTONOMOUS_LOOP = AutonomousResearchLoop(
            controller=sf.GLOBAL_SAFETY_CONTROLLER,
            orchestrator=self.fake,
            db_path=self.db_path,
        )
        with get_db_context(self.db_path) as conn:
            conn.execute(
                "UPDATE autonomous_settings SET enabled = 0, topic = '', "
                "frequency_seconds = 3600, next_run_at = NULL, last_run_at = NULL, "
                "last_outcome = NULL, status = 'OFF' WHERE id = 1;"
            )

    def request(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        raw = response.read()
        status = response.status
        conn.close()
        return status, raw

    def post_json(self, path, payload):
        return self.request(
            "POST",
            path,
            headers={"Content-Type": "application/json"},
            body=json.dumps(payload),
        )

    def settings(self):
        status, raw = self.request("GET", "/api/autonomous")
        self.assertEqual(status, 200)
        return json.loads(raw)

    def test_get_settings_authenticated(self):
        data = self.settings()
        self.assertEqual(data["enabled"], 0)
        self.assertEqual(data["status"], "OFF")
        self.assertNotIn("api_key", data)

    def test_unauthenticated_requests_rejected(self):
        sf.AUTH_MODE = "required"
        sf.API_KEY = "secret"
        sf.AUTH_ENABLED = True
        os.environ["SCHOLARFLOW_AUTH_MODE"] = "required"
        os.environ["SCHOLARFLOW_API_KEY"] = "secret"
        try:
            status, _ = self.request("GET", "/api/autonomous")
            self.assertEqual(status, 401)
        finally:
            sf.AUTH_MODE = "development"
            sf.API_KEY = None
            sf.AUTH_ENABLED = False
            os.environ["SCHOLARFLOW_AUTH_MODE"] = "development"
            os.environ.pop("SCHOLARFLOW_API_KEY", None)

    def test_configure_rejects_long_topic(self):
        status, _ = self.post_json(
            "/api/autonomous/configure", {"topic": "x" * 501}
        )
        self.assertEqual(status, 400)

    def test_configure_rejects_low_frequency(self):
        status, _ = self.post_json(
            "/api/autonomous/configure", {"frequency_seconds": 100}
        )
        self.assertEqual(status, 400)

    def test_configure_persists_topic_and_frequency(self):
        status, _ = self.post_json(
            "/api/autonomous/configure",
            {"topic": "Agents", "frequency_seconds": 1200},
        )
        self.assertEqual(status, 200)
        data = self.settings()
        self.assertEqual(data["topic"], "Agents")
        self.assertEqual(data["frequency_seconds"], 1200)

    def test_enable_persists_without_immediate_run(self):
        status, _ = self.post_json("/api/autonomous/enable", {})
        self.assertEqual(status, 200)
        self.assertEqual(self.settings()["enabled"], 1)
        result = sf.GLOBAL_AUTONOMOUS_LOOP.tick()
        self.assertEqual(result.status, "SKIPPED_NOT_DUE")
        self.assertEqual(self.fake.calls, [])

    def test_pause_and_resume_persist_states(self):
        self.post_json("/api/autonomous/pause", {})
        self.assertEqual(self.settings()["status"], "PAUSED")
        self.post_json("/api/autonomous/resume", {})
        self.assertEqual(self.settings()["status"], "SCHEDULED")

    def test_disable_prevents_subsequent_discovery(self):
        self.post_json("/api/autonomous/disable", {})
        self.assertEqual(self.settings()["enabled"], 0)
        result = sf.GLOBAL_AUTONOMOUS_LOOP.tick()
        self.assertEqual(result.status, "SKIPPED_DISABLED")
        self.assertEqual(self.fake.calls, [])

    def test_emergency_stop_blocks_autonomous_discovery(self):
        sf.GLOBAL_SAFETY_CONTROLLER.emergency_stop()
        self.post_json("/api/autonomous/enable", {})
        self.assertEqual(self.settings()["status"], "STOPPED")
        result = sf.GLOBAL_AUTONOMOUS_LOOP.tick()
        self.assertEqual(result.status, "SKIPPED_EMERGENCY_STOP")
        self.assertEqual(self.fake.calls, [])

    def test_responses_do_not_leak_credentials(self):
        sf.AUTH_MODE = "required"
        sf.API_KEY = "topsecret"
        sf.AUTH_ENABLED = True
        os.environ["SCHOLARFLOW_AUTH_MODE"] = "required"
        os.environ["SCHOLARFLOW_API_KEY"] = "topsecret"
        try:
            status, raw = self.request(
                "GET", "/api/autonomous", headers={"Authorization": "Bearer topsecret"}
            )
            self.assertEqual(status, 200)
            self.assertNotIn(b"topsecret", raw)
        finally:
            sf.AUTH_MODE = "development"
            sf.API_KEY = None
            sf.AUTH_ENABLED = False
            os.environ["SCHOLARFLOW_AUTH_MODE"] = "development"
            os.environ.pop("SCHOLARFLOW_API_KEY", None)


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        shutil.rmtree(_TEMP_DIR, ignore_errors=True)