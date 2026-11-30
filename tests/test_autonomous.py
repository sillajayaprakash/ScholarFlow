"""Focused, isolated tests for the autonomous research loop (Stage A2).

Every database lives in a fresh temporary directory outside the repository and
all discovery/controller dependencies are faked, so no network, Gemini, arXiv,
server, or browser activity can occur.
"""

import json
import os
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import db.init_db as init_db
from agent import autonomous
from agent.controller import AgentStatus, RunMetrics, SafetyController
from db.connection import get_db_context

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


class FakeOrchestrator:
    """Records discovery calls; never touches the network or Gemini."""

    def __init__(self, metrics=None, error=None, gate=None, started=None, on_run=None):
        self.calls = []
        self.metrics = metrics or RunMetrics(
            run_id="run_fake",
            workflow_type="Literature Discovery",
            status=AgentStatus.COMPLETED,
        )
        self.error = error
        self.gate = gate
        self.started = started
        self.on_run = on_run

    def run_discovery_workflow(self, topic, categories=None, max_papers=5, session=None):
        self.calls.append({"topic": topic, "max_papers": max_papers})
        if self.started is not None:
            self.started.set()
        if self.gate is not None:
            self.gate.wait(5)
        if self.on_run is not None:
            self.on_run()
        if self.error is not None:
            raise self.error
        return self.metrics


class AutonomousLoopTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="scholarflow_autonomous_")
        self.db_path = os.path.join(self._tmp.name, "autonomous.db")
        self.backup_dir = os.path.join(self._tmp.name, "backups")
        self._env = mock.patch.dict(
            os.environ,
            {"SCHOLARFLOW_STATE_PATH": os.path.join(self._tmp.name, "stop.flag")},
        )
        self._env.start()
        self.addCleanup(self._env.stop)

        conn = sqlite3.connect(self.db_path, isolation_level=None)
        try:
            init_db.initialize_fresh_database(conn)
            init_db.run_migrations(conn, backup_dir=self.backup_dir)
        finally:
            conn.close()

        self.now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        self.clock = lambda: self.now

    def tearDown(self):
        self._tmp.cleanup()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _make_loop(self, orchestrator=None, controller=None, db_path=None, clock=None):
        return autonomous.AutonomousResearchLoop(
            controller=controller,
            orchestrator=orchestrator,
            db_path=db_path or self.db_path,
            clock=clock or self.clock,
        )

    def _row(self):
        with get_db_context(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM autonomous_settings WHERE id = 1;"
            ).fetchone()
            return dict(row) if row is not None else None

    def _update_settings(self, **fields):
        allowed = {
            "enabled",
            "topic",
            "frequency_seconds",
            "next_run_at",
            "last_run_at",
            "last_outcome",
            "status",
            "updated_at",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise AssertionError(f"unknown settings columns: {sorted(unknown)}")
        assignments = ", ".join(f"{name} = ?" for name in fields)
        with get_db_context(self.db_path) as conn:
            conn.execute(
                f"UPDATE autonomous_settings SET {assignments} WHERE id = 1;",
                tuple(fields.values()),
            )

    def _enable(self, **overrides):
        values = {"enabled": 1, "status": "SCHEDULED", "next_run_at": None}
        values.update(overrides)
        self._update_settings(**values)

    @staticmethod
    def _ts(value):
        return autonomous._format_ts(value)

    # ------------------------------------------------------------------
    # 1-2. Missing table / missing row
    # ------------------------------------------------------------------
    def test_missing_settings_table_handled_safely(self):
        path = os.path.join(self._tmp.name, "v1_only.db")
        conn = sqlite3.connect(path, isolation_level=None)
        try:
            init_db.initialize_fresh_database(conn)
        finally:
            conn.close()
        fake = FakeOrchestrator()
        result = self._make_loop(orchestrator=fake, db_path=path).tick()
        self.assertEqual(result.status, autonomous.SETTINGS_UNAVAILABLE)
        self.assertEqual(fake.calls, [])

    def test_missing_settings_row_handled_safely(self):
        with get_db_context(self.db_path) as conn:
            conn.execute("DELETE FROM autonomous_settings WHERE id = 1;")
        fake = FakeOrchestrator()
        result = self._make_loop(orchestrator=fake).tick()
        self.assertEqual(result.status, autonomous.SKIPPED_SETTINGS_MISSING)
        self.assertEqual(fake.calls, [])

    # ------------------------------------------------------------------
    # 3-7. Skip conditions
    # ------------------------------------------------------------------
    def test_disabled_mode_does_not_execute_discovery(self):
        fake = FakeOrchestrator()
        result = self._make_loop(orchestrator=fake).tick()
        self.assertEqual(result.status, autonomous.SKIPPED_DISABLED)
        self.assertEqual(fake.calls, [])

    def test_not_due_schedule_does_not_execute_discovery(self):
        self._enable(next_run_at=self._ts(self.now + timedelta(hours=1)))
        fake = FakeOrchestrator()
        result = self._make_loop(orchestrator=fake).tick()
        self.assertEqual(result.status, autonomous.SKIPPED_NOT_DUE)
        self.assertEqual(fake.calls, [])

    def test_paused_mode_does_not_execute_discovery(self):
        self._enable(status="PAUSED")
        fake = FakeOrchestrator()
        result = self._make_loop(orchestrator=fake).tick()
        self.assertEqual(result.status, autonomous.SKIPPED_PAUSED)
        self.assertEqual(fake.calls, [])

    def test_emergency_stop_does_not_execute_discovery(self):
        self._enable()
        controller = SafetyController()
        controller.emergency_stop()
        fake = FakeOrchestrator()
        result = self._make_loop(orchestrator=fake, controller=controller).tick()
        self.assertEqual(result.status, autonomous.SKIPPED_EMERGENCY_STOP)
        self.assertEqual(fake.calls, [])

    def test_busy_controller_does_not_execute_discovery(self):
        self._enable()
        controller = SafetyController()
        controller.start_run("Manual Workflow")
        fake = FakeOrchestrator()
        result = self._make_loop(orchestrator=fake, controller=controller).tick()
        self.assertEqual(result.status, autonomous.SKIPPED_BUSY)
        self.assertEqual(fake.calls, [])

    # ------------------------------------------------------------------
    # 8-10. Successful execution, target, cap
    # ------------------------------------------------------------------
    def test_successful_run_executes_discovery_once(self):
        self._enable()
        fake = FakeOrchestrator()
        result = self._make_loop(orchestrator=fake).tick()
        self.assertEqual(result.status, autonomous.RUN_COMPLETED)
        self.assertEqual(len(fake.calls), 1)

    def test_discovery_target_defaults_to_three(self):
        self._enable()
        fake = FakeOrchestrator()
        self._make_loop(orchestrator=fake).tick()
        self.assertEqual(fake.calls[0]["max_papers"], 3)

    def test_hard_cap_of_five_enforced(self):
        self.assertEqual(autonomous.HARD_CAP_PAPERS, 5)
        self._enable()
        fake = FakeOrchestrator()
        self._make_loop(orchestrator=fake).tick()
        self.assertLessEqual(fake.calls[0]["max_papers"], autonomous.HARD_CAP_PAPERS)

    # ------------------------------------------------------------------
    # 11-13. Frequency, schedule, outcome persistence
    # ------------------------------------------------------------------
    def test_invalid_frequency_is_clamped(self):
        self._enable(frequency_seconds=10)
        fake = FakeOrchestrator()
        self._make_loop(orchestrator=fake).tick()
        row = self._row()
        delta = autonomous._parse_ts(row["next_run_at"]) - self.now
        self.assertGreaterEqual(delta, timedelta(seconds=autonomous.MIN_INTERVAL_SECONDS))

    def test_malformed_frequency_falls_back_to_default(self):
        self._enable(frequency_seconds="not-a-number")
        fake = FakeOrchestrator()
        self._make_loop(orchestrator=fake).tick()
        row = self._row()
        delta = autonomous._parse_ts(row["next_run_at"]) - self.now
        self.assertEqual(delta, timedelta(seconds=autonomous.DEFAULT_FREQUENCY_SECONDS))

    def test_next_run_timestamp_persisted(self):
        self._enable(frequency_seconds=900)
        fake = FakeOrchestrator()
        self._make_loop(orchestrator=fake).tick()
        self.assertEqual(self._row()["next_run_at"], self._ts(self.now + timedelta(seconds=900)))

    def test_outcome_and_run_timestamp_persist(self):
        self._enable()
        fake = FakeOrchestrator()
        self._make_loop(orchestrator=fake).tick()
        row = self._row()
        self.assertEqual(row["last_run_at"], self._ts(self.now))
        payload = json.loads(row["last_outcome"])
        self.assertEqual(payload["outcome"], autonomous.RUN_COMPLETED)
        self.assertEqual(payload["consecutive_failures"], 0)

    # ------------------------------------------------------------------
    # 14-16. Failure handling
    # ------------------------------------------------------------------
    def test_discovery_failure_is_caught(self):
        self._enable()
        fake = FakeOrchestrator(error=RuntimeError("boom"))
        result = self._make_loop(orchestrator=fake).tick()
        self.assertEqual(result.status, autonomous.RUN_FAILED)
        self.assertEqual(result.consecutive_failures, 1)

    def test_three_consecutive_failures_auto_pause(self):
        self._enable()
        fake = FakeOrchestrator(error=RuntimeError("boom"))
        loop = self._make_loop(orchestrator=fake)
        for _ in range(3):
            self._update_settings(next_run_at=None, status="SCHEDULED")
            result = loop.tick()
        self.assertEqual(result.status, autonomous.RUN_FAILED)
        self.assertEqual(result.consecutive_failures, 3)
        row = self._row()
        self.assertEqual(row["status"], "ERROR")
        self.assertEqual(row["enabled"], 0)

    def test_success_resets_consecutive_failures(self):
        self._enable()
        fake = FakeOrchestrator(error=RuntimeError("boom"))
        loop = self._make_loop(orchestrator=fake)
        for _ in range(2):
            self._update_settings(next_run_at=None, status="SCHEDULED")
            loop.tick()
        fake.error = None
        self._update_settings(next_run_at=None, status="SCHEDULED")
        result = loop.tick()
        self.assertEqual(result.status, autonomous.RUN_COMPLETED)
        self.assertEqual(result.consecutive_failures, 0)
        self.assertEqual(json.loads(self._row()["last_outcome"])["consecutive_failures"], 0)

    # ------------------------------------------------------------------
    # 17-19. Cancellation, overlap, claim
    # ------------------------------------------------------------------
    def test_emergency_stop_during_run_prevents_continuation(self):
        self._enable()
        controller = SafetyController()
        fake = FakeOrchestrator(
            metrics=RunMetrics(
                run_id="run_stopped",
                workflow_type="Literature Discovery",
                status=AgentStatus.STOPPED,
            ),
            on_run=controller.emergency_stop,
        )
        result = self._make_loop(orchestrator=fake, controller=controller).tick()
        self.assertEqual(result.status, autonomous.RUN_STOPPED)
        self.assertEqual(self._row()["status"], "STOPPED")

    def test_overlapping_ticks_cannot_run_discovery_twice(self):
        self._enable()
        gate = threading.Event()
        started = threading.Event()
        fake = FakeOrchestrator(gate=gate, started=started)
        loop = self._make_loop(orchestrator=fake)
        results = []
        first = threading.Thread(target=lambda: results.append(loop.tick()))
        first.start()
        self.assertTrue(started.wait(5))
        second = threading.Thread(target=lambda: results.append(loop.tick()))
        second.start()
        gate.set()
        first.join(10)
        second.join(10)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(len(results), 2)
        self.assertIn(autonomous.RUN_COMPLETED, [r.status for r in results])

    def test_running_status_prevents_duplicate_claim(self):
        self._enable(status="RUNNING")
        fake = FakeOrchestrator()
        result = self._make_loop(orchestrator=fake).tick()
        self.assertEqual(result.status, autonomous.SKIPPED_BUSY)
        self.assertEqual(fake.calls, [])

    # ------------------------------------------------------------------
    # 20. Isolation
    # ------------------------------------------------------------------
    def test_all_paths_inside_temp_directory(self):
        self.assertTrue(os.path.abspath(self.db_path).startswith(self._tmp.name))
        self.assertFalse(os.path.abspath(self.db_path).startswith(REPO_ROOT))
        self._enable()
        self._make_loop(orchestrator=FakeOrchestrator()).tick()
        for name in os.listdir(self.backup_dir):
            self.assertTrue(
                os.path.abspath(os.path.join(self.backup_dir, name)).startswith(
                    self._tmp.name
                )
            )


if __name__ == "__main__":
    unittest.main()