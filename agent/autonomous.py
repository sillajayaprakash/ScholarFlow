"""Autonomous research loop engine (Stage A2).

Discovery-only, opt-in, and bounded. This module never starts a thread and
never schedules itself; a later stage is responsible for calling
:meth:`AutonomousResearchLoop.tick` on a cadence.

Safety properties:
- Autonomous mode is OFF by default (the A1 singleton row defaults to disabled).
- Only the existing discovery workflow is executed; no Gemini/analysis/brief.
- Every run is capped at ``HARD_CAP_PAPERS`` (5) with a default target of 3.
- The existing :class:`~agent.controller.SafetyController` owns cancellation,
  emergency stop, tool authorization, and single-run concurrency.
- A due run is claimed atomically in SQLite so two ticks cannot run it twice.
"""

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional, Tuple

import db.repository as repo
from agent.controller import AgentStatus, SafetyController
from agent.orchestrator import ScholarOrchestrator
from db.connection import create_connection, get_db_context

DEFAULT_TARGET_PAPERS = 3
HARD_CAP_PAPERS = 5
MIN_INTERVAL_SECONDS = 900
HARD_MIN_FREQUENCY_SECONDS = 300
DEFAULT_FREQUENCY_SECONDS = 3600
MAX_CONSECUTIVE_FAILURES = 3
DEFAULT_TOPIC = "Autonomous AI Agents"

SKIPPED_DISABLED = "SKIPPED_DISABLED"
SKIPPED_NOT_DUE = "SKIPPED_NOT_DUE"
SKIPPED_PAUSED = "SKIPPED_PAUSED"
SKIPPED_EMERGENCY_STOP = "SKIPPED_EMERGENCY_STOP"
SKIPPED_BUSY = "SKIPPED_BUSY"
SKIPPED_ALREADY_CLAIMED = "SKIPPED_ALREADY_CLAIMED"
SKIPPED_SETTINGS_MISSING = "SKIPPED_SETTINGS_MISSING"
SETTINGS_UNAVAILABLE = "SETTINGS_UNAVAILABLE"
RUN_COMPLETED = "RUN_COMPLETED"
RUN_FAILED = "RUN_FAILED"
RUN_STOPPED = "RUN_STOPPED"

_TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _format_ts(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime(_TS_FORMAT)


def _parse_ts(value: Any) -> Optional[datetime]:
    """Parse a persisted UTC timestamp, returning None when absent/malformed."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, _TS_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


@dataclass
class AutonomousTickResult:
    """Structured outcome of a single bounded ``tick()`` invocation."""

    status: str
    detail: str = ""
    run_id: Optional[str] = None
    papers_fetched: int = 0
    papers_saved: int = 0
    next_run_at: Optional[str] = None
    consecutive_failures: int = 0


class AutonomousResearchLoop:
    """Opt-in, discovery-only autonomous loop driven by ``tick()`` calls."""

    def __init__(
        self,
        controller: Optional[SafetyController] = None,
        orchestrator: Optional[Any] = None,
        db_path: Optional[str] = None,
        clock: Optional[Callable[[], datetime]] = None,
    ):
        self.controller = controller or SafetyController()
        self.db_path = db_path
        self.orchestrator = orchestrator or ScholarOrchestrator(
            controller=self.controller, db_path=db_path
        )
        self._clock = clock or _utc_now
        self._tick_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def tick(self) -> AutonomousTickResult:
        """Run at most one bounded autonomous discovery cycle."""
        with self._tick_lock:
            return self._tick_locked()

    # ------------------------------------------------------------------
    # Tick flow
    # ------------------------------------------------------------------
    def _tick_locked(self) -> AutonomousTickResult:
        now = self._coerce_now()
        now_iso = _format_ts(now)

        try:
            settings = self._read_settings()
        except sqlite3.OperationalError as exc:
            return AutonomousTickResult(
                status=SETTINGS_UNAVAILABLE,
                detail=f"autonomous_settings table unavailable: {exc}",
            )
        except Exception as exc:  # pragma: no cover - defensive boundary
            return AutonomousTickResult(
                status=SETTINGS_UNAVAILABLE,
                detail=f"autonomous_settings read failed: {exc}",
            )

        if settings is None:
            return AutonomousTickResult(
                status=SKIPPED_SETTINGS_MISSING,
                detail="autonomous_settings row id=1 is missing",
            )

        if self.controller.is_stopped():
            return AutonomousTickResult(
                status=SKIPPED_EMERGENCY_STOP,
                detail="emergency stop is active",
            )

        if not self._is_enabled(settings):
            return AutonomousTickResult(
                status=SKIPPED_DISABLED, detail="autonomous mode is disabled"
            )

        if self._is_paused(settings):
            return AutonomousTickResult(
                status=SKIPPED_PAUSED, detail="autonomous mode is paused"
            )

        if self.controller.is_busy():
            return AutonomousTickResult(
                status=SKIPPED_BUSY, detail="controller is already running a workflow"
            )

        claimed, reason, snapshot = self._claim_due_run(now, now_iso)
        if not claimed:
            if reason == "missing":
                return AutonomousTickResult(
                    status=SKIPPED_SETTINGS_MISSING,
                    detail="autonomous_settings row id=1 is missing",
                )
            if reason == "running":
                return AutonomousTickResult(
                    status=SKIPPED_BUSY,
                    detail="another autonomous run is already in progress",
                )
            if reason == "not_due":
                return AutonomousTickResult(
                    status=SKIPPED_NOT_DUE, detail="scheduled run is not due yet"
                )
            return AutonomousTickResult(
                status=SKIPPED_ALREADY_CLAIMED,
                detail="scheduled run was already claimed",
            )

        return self._execute_claimed_run(snapshot, now, now_iso)

    def _execute_claimed_run(
        self, snapshot: Dict[str, Any], now: datetime, now_iso: str
    ) -> AutonomousTickResult:
        topic = str(snapshot.get("topic") or "").strip() or DEFAULT_TOPIC
        frequency = self._normalize_frequency(snapshot.get("frequency_seconds"))
        previous_failures = self._previous_failures(snapshot)

        metrics = None
        error: Optional[BaseException] = None
        try:
            metrics = self.orchestrator.run_discovery_workflow(
                topic=topic, max_papers=DEFAULT_TARGET_PAPERS
            )
        except Exception as exc:  # autonomous boundary must not crash the caller
            error = exc

        run_id = getattr(metrics, "run_id", None)
        papers_fetched = int(getattr(metrics, "papers_fetched", 0) or 0)
        papers_saved = int(getattr(metrics, "papers_saved", 0) or 0)

        if self.controller.is_stopped():
            outcome, failures, status = RUN_STOPPED, previous_failures, "STOPPED"
            detail = "stopped by emergency stop"
        elif error is not None:
            failures = previous_failures + 1
            outcome, status = RUN_FAILED, "SCHEDULED"
            detail = f"discovery raised {type(error).__name__}: {error}"
        elif metrics is None:
            failures = previous_failures + 1
            outcome, status = RUN_FAILED, "SCHEDULED"
            detail = "discovery returned no metrics"
        elif metrics.status == AgentStatus.COMPLETED:
            failures = 0
            outcome, status = RUN_COMPLETED, "SCHEDULED"
            detail = (
                f"discovery completed: fetched={papers_fetched}, saved={papers_saved}"
            )
        elif metrics.status == AgentStatus.STOPPED:
            failures = previous_failures
            outcome, status = RUN_STOPPED, "STOPPED"
            detail = "discovery stopped by cancellation"
        else:
            failures = previous_failures + 1
            outcome, status = RUN_FAILED, "SCHEDULED"
            detail = f"discovery finished with status {metrics.status.value}"

        disable = False
        if failures >= MAX_CONSECUTIVE_FAILURES:
            status = "ERROR"
            disable = True
            detail = f"{detail}; auto-paused after {failures} consecutive failures"

        next_run_iso = _format_ts(now + timedelta(seconds=frequency))
        last_outcome = json.dumps(
            {
                "outcome": outcome,
                "consecutive_failures": failures,
                "detail": detail,
                "run_id": run_id,
                "papers_fetched": papers_fetched,
                "papers_saved": papers_saved,
            }
        )

        persisted = True
        try:
            self._write_outcome(
                now_iso=now_iso,
                next_run_iso=next_run_iso,
                status=status,
                last_outcome=last_outcome,
                disable=disable,
            )
        except Exception as exc:  # persistence failure must not crash the caller
            persisted = False
            detail = f"{detail}; outcome persistence failed: {exc}"

        self._log(
            run_id,
            f"Autonomous tick {outcome}: {detail}",
            "success" if outcome == RUN_COMPLETED else "warning",
        )

        return AutonomousTickResult(
            status=outcome,
            detail=detail,
            run_id=run_id,
            papers_fetched=papers_fetched,
            papers_saved=papers_saved,
            next_run_at=next_run_iso if persisted else None,
            consecutive_failures=failures,
        )

    # ------------------------------------------------------------------
    # Settings access
    # ------------------------------------------------------------------
    def _read_settings(self) -> Optional[Dict[str, Any]]:
        with get_db_context(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM autonomous_settings WHERE id = 1;"
            ).fetchone()
            return dict(row) if row is not None else None

    def _claim_due_run(
        self, now: datetime, now_iso: str
    ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """Atomically claim a due run; returns (claimed, reason, snapshot)."""
        conn = create_connection(self.db_path)
        conn.isolation_level = None
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute(
                "SELECT * FROM autonomous_settings WHERE id = 1;"
            ).fetchone()
            if row is None:
                conn.execute("ROLLBACK;")
                return False, "missing", None
            snapshot = dict(row)
            if str(snapshot.get("status") or "").upper() == "RUNNING":
                conn.execute("ROLLBACK;")
                return False, "running", None
            if not self._is_due(snapshot.get("next_run_at"), now):
                conn.execute("ROLLBACK;")
                return False, "not_due", None
            conn.execute(
                "UPDATE autonomous_settings "
                "SET status = 'RUNNING', updated_at = ? WHERE id = 1;",
                (now_iso,),
            )
            conn.execute("COMMIT;")
            return True, "claimed", snapshot
        except Exception:
            if conn.in_transaction:
                try:
                    conn.execute("ROLLBACK;")
                except sqlite3.DatabaseError:
                    pass
            raise
        finally:
            conn.close()

    def _write_outcome(
        self,
        now_iso: str,
        next_run_iso: str,
        status: str,
        last_outcome: str,
        disable: bool,
    ) -> None:
        conn = create_connection(self.db_path)
        conn.isolation_level = None
        try:
            conn.execute("BEGIN IMMEDIATE;")
            if disable:
                conn.execute(
                    "UPDATE autonomous_settings SET last_run_at = ?, "
                    "last_outcome = ?, status = ?, next_run_at = ?, "
                    "enabled = 0, updated_at = ? WHERE id = 1;",
                    (now_iso, last_outcome, status, next_run_iso, now_iso),
                )
            else:
                conn.execute(
                    "UPDATE autonomous_settings SET last_run_at = ?, "
                    "last_outcome = ?, status = ?, next_run_at = ?, "
                    "updated_at = ? WHERE id = 1;",
                    (now_iso, last_outcome, status, next_run_iso, now_iso),
                )
            conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                try:
                    conn.execute("ROLLBACK;")
                except sqlite3.DatabaseError:
                    pass
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _coerce_now(self) -> datetime:
        value = self._clock()
        if not isinstance(value, datetime):
            return _utc_now()
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _is_enabled(settings: Dict[str, Any]) -> bool:
        try:
            return int(settings.get("enabled") or 0) == 1
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _is_paused(settings: Dict[str, Any]) -> bool:
        return str(settings.get("status") or "").upper() == "PAUSED"

    @staticmethod
    def _is_due(value: Any, now: datetime) -> bool:
        parsed = _parse_ts(value)
        if parsed is None:
            # Missing or malformed schedule is treated as due exactly once;
            # the claim immediately persists a fresh next_run_at, so no spin.
            return True
        return now >= parsed

    @staticmethod
    def _normalize_frequency(value: Any) -> int:
        try:
            frequency = int(value)
        except (TypeError, ValueError):
            return DEFAULT_FREQUENCY_SECONDS
        if frequency < HARD_MIN_FREQUENCY_SECONDS:
            frequency = HARD_MIN_FREQUENCY_SECONDS
        if frequency < MIN_INTERVAL_SECONDS:
            frequency = MIN_INTERVAL_SECONDS
        return frequency

    @staticmethod
    def _previous_failures(settings: Dict[str, Any]) -> int:
        raw = settings.get("last_outcome")
        if not raw:
            return 0
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return 0
        count = data.get("consecutive_failures", 0) if isinstance(data, dict) else 0
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            return 0
        return count

    def _log(self, run_id: Optional[str], message: str, status: str) -> None:
        try:
            repo.insert_agent_log(
                run_id=run_id or "autonomous",
                event_type="autonomous",
                tool_name="AutonomousResearchLoop",
                message=message,
                status=status,
                db_path=self.db_path,
            )
        except Exception:
            # Logging must never break the loop.
            pass