"""Safety Controller and thread-safe StopToken for ScholarFlow.

Provides:
- StopToken: Thread-safe cancellation mechanism for immediate emergency stops.
- AgentStatus: Enum representing agent lifecycle states.
- RunMetrics: Dataclass capturing workflow execution performance and counts.
- SafetyController: Enforces bounded execution constraints (max 5-10 papers, step limits,
  cumulative session paper limits, tool allowlist, persistent stop state, and audit hooks),
  prevents duplicate concurrent runs, and tracks execution status.

Stage 1 (Phase 5D): controller primitives only. The orchestrator is wired in Stage 2.
"""

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional


class AgentStatus(str, Enum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    STOPPED = "STOPPED"
    FAILED = "FAILED"
    LIMIT_REACHED = "LIMIT_REACHED"


class ControllerStoppedError(RuntimeError):
    """Raised when a run is rejected because the controller is stopped."""


class WorkflowBusyError(RuntimeError):
    """Raised when a workflow is rejected because another run is active."""


class ToolDeniedError(Exception):
    """Raised when an unauthorized tool is invoked."""


class StopToken:
    """Thread-safe cancellation token for halting autonomous agent workflows."""

    def __init__(self):
        self._stop_event = threading.Event()
        self._stop_reason: Optional[str] = None
        self._lock = threading.Lock()

    def request_stop(self, reason: str = "User requested emergency stop"):
        """Request workflow cancellation."""
        with self._lock:
            self._stop_reason = reason
            self._stop_event.set()

    def reset(self):
        """Reset the token for a new workflow run."""
        with self._lock:
            self._stop_reason = None
            self._stop_event.clear()

    def is_stopped(self) -> bool:
        """Check if cancellation has been requested."""
        return self._stop_event.is_set()

    @property
    def reason(self) -> Optional[str]:
        """Return the reason why stop was requested."""
        with self._lock:
            return self._stop_reason


@dataclass
class RunMetrics:
    """Captures real-time execution statistics for an agent workflow run."""
    run_id: str
    workflow_type: str
    status: AgentStatus = AgentStatus.IDLE
    current_step: str = "Initialized"
    start_time: float = field(default_factory=time.time)
    end_time: Optional[float] = None
    papers_fetched: int = 0
    papers_saved: int = 0
    duplicates_skipped: int = 0
    uncertain_flagged: int = 0
    analyses_completed: int = 0
    steps_used: int = 0
    errors_encountered: List[str] = field(default_factory=list)
    step_logs: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def duration_seconds(self) -> float:
        end = self.end_time or time.time()
        return round(end - self.start_time, 2)


class SafetyController:
    """Enforces safety guardrails, bounded iterations, and lifecycle concurrency controls."""

    # Hard safety constraints
    DEFAULT_MAX_PAPERS = 5
    ABSOLUTE_MAX_PAPERS = 10
    MAX_WORKFLOW_STEPS = 100
    STEP_TIMEOUT_SECONDS = 60.0
    SESSION_MAX_PAPERS = 50

    # Tools the orchestrator is permitted to invoke (default-deny).
    ALLOWED_TOOLS = frozenset({
        "search_arxiv",
        "check_paper_duplicate",
        "insert_paper",
        "sanitize_paper_content",
        "analyze_paper_text",
        "insert_analysis",
        "generate_weekly_brief",
    })

    def __init__(self):
        self._run_lock = threading.Lock()
        self._stop_token = StopToken()
        self._current_run: Optional[RunMetrics] = None
        self._run_history: List[RunMetrics] = []
        self._cumulative_papers_saved = 0
        self._audit_sink: Optional[Callable[[str, Optional[str], Dict[str, Any]], None]] = None
        self._last_audit_error: Optional[str] = None
        self._load_stop_state()

    # ------------------------------------------------------------------
    # Stop state persistence (atomic, app-root relative, env override)
    # ------------------------------------------------------------------
    @staticmethod
    def _state_file_path() -> str:
        override = os.getenv("SCHOLARFLOW_STATE_PATH")
        if override:
            return override
        app_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return os.path.join(app_root, "scholarflow_state", "stop.flag")

    def _write_stop_state(self, stopped: bool, reason: Optional[str]) -> None:
        path = self._state_file_path()
        try:
            directory = os.path.dirname(path) or "."
            os.makedirs(directory, exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump({"stopped": bool(stopped), "reason": reason, "ts": time.time()}, handle)
            os.replace(tmp, path)
        except Exception:
            # Persistence failure must never bypass an in-memory stop.
            self._last_audit_error = "state_write_failed"

    def _load_stop_state(self) -> None:
        path = self._state_file_path()
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict) and data.get("stopped"):
                self._stop_token.request_stop(data.get("reason") or "Stopped (persisted state)")
        except FileNotFoundError:
            return
        except Exception:
            # Fail safe: unreadable/corrupted state is treated as stopped.
            self._stop_token.request_stop("State file unreadable; failing safe")
            self._audit("controller_failure", metadata={"reason": "state_unreadable"})

    # ------------------------------------------------------------------
    # Audit infrastructure (never raises; never logs secrets)
    # ------------------------------------------------------------------
    def set_audit_sink(self, sink: Callable[[str, Optional[str], Dict[str, Any]], None]) -> None:
        self._audit_sink = sink

    def _audit(self, event_type: str, run_id: Optional[str] = None,
               metadata: Optional[Dict[str, Any]] = None) -> None:
        if self._audit_sink is None:
            return
        try:
            self._audit_sink(event_type, run_id, metadata or {})
        except Exception:
            # Audit failure must not undo safety actions or leak details.
            self._last_audit_error = "audit_sink_failed"

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------
    @property
    def stop_token(self) -> StopToken:
        return self._stop_token

    @property
    def cumulative_papers_saved(self) -> int:
        with self._run_lock:
            return self._cumulative_papers_saved

    def is_stopped(self) -> bool:
        return self._stop_token.is_stopped()

    def is_busy(self) -> bool:
        """Check if an autonomous workflow is currently executing."""
        with self._run_lock:
            return self._current_run is not None and self._current_run.status == AgentStatus.RUNNING

    def get_current_metrics(self) -> Optional[RunMetrics]:
        """Return metrics of the currently active or most recent run."""
        with self._run_lock:
            return self._current_run

    def get_run_history(self) -> List[RunMetrics]:
        """Return historical workflow run summaries."""
        with self._run_lock:
            return list(self._run_history)

    # ------------------------------------------------------------------
    # Run lifecycle
    # ------------------------------------------------------------------
    def start_run(self, workflow_type: str) -> RunMetrics:
        """Initialize a new workflow run, enforcing single-run concurrency and stop state.

        Raises:
            ControllerStoppedError: If the controller is stopped.
            RuntimeError: If another workflow is already active.
        """
        rejected = False
        metrics: Optional[RunMetrics] = None
        with self._run_lock:
            if self._stop_token.is_stopped():
                rejected = True
            elif self._current_run is not None and self._current_run.status == AgentStatus.RUNNING:
                raise WorkflowBusyError(
                    f"Cannot start '{workflow_type}': Workflow '{self._current_run.workflow_type}' "
                    f"(Run ID: {self._current_run.run_id}) is currently running."
                )
            else:
                run_id = f"run_{uuid.uuid4().hex[:8]}"
                metrics = RunMetrics(
                    run_id=run_id,
                    workflow_type=workflow_type,
                    status=AgentStatus.RUNNING,
                    current_step="Starting workflow",
                )
                self._current_run = metrics
        if rejected:
            self._audit("start_rejected", metadata={"workflow": workflow_type})
            raise ControllerStoppedError("Workflow rejected: controller is stopped.")
        return metrics  # type: ignore[return-value]

    def consume_step(self, step_name: str) -> bool:
        """Consume one workflow step. Returns False when the step limit is reached."""
        limit_event = False
        run_id: Optional[str] = None
        with self._run_lock:
            run = self._current_run
            if run is None or run.status != AgentStatus.RUNNING:
                return False
            run_id = run.run_id
            if run.steps_used >= self.MAX_WORKFLOW_STEPS:
                run.status = AgentStatus.LIMIT_REACHED
                run.current_step = f"Step limit reached at: {step_name}"
                run.end_time = time.time()
                limit_event = True
            else:
                run.steps_used += 1
                run.current_step = step_name
        if limit_event:
            self._audit("step_limit_reached", run_id=run_id,
                        metadata={"limit": self.MAX_WORKFLOW_STEPS})
            return False
        return True

    def check_cancellation(self, step_name: str) -> bool:
        """Verify whether cancellation was signaled. Updates metrics if stopped."""
        if self._stop_token.is_stopped():
            with self._run_lock:
                if self._current_run and self._current_run.status == AgentStatus.RUNNING:
                    self._current_run.status = AgentStatus.STOPPED
                    self._current_run.current_step = f"Stopped at: {step_name}"
                    self._current_run.end_time = time.time()
            return True
        return False

    def finish_run(self, status: AgentStatus = AgentStatus.COMPLETED, error_msg: Optional[str] = None):
        """Finalize the active workflow run and archive metrics."""
        with self._run_lock:
            if self._current_run:
                self._current_run.status = status
                self._current_run.end_time = time.time()
                if error_msg:
                    self._current_run.errors_encountered.append(error_msg)
                self._run_history.append(self._current_run)

    # ------------------------------------------------------------------
    # Emergency stop / recovery
    # ------------------------------------------------------------------
    def emergency_stop(self, reason: str = "Emergency STOP triggered by user"):
        """Trigger an instant, responsive emergency stop.

        Order: set stop state first, then persist, then audit. Audit failures
        never undo the stop.
        """
        self._stop_token.request_stop(reason)
        with self._run_lock:
            if self._current_run and self._current_run.status == AgentStatus.RUNNING:
                self._current_run.status = AgentStatus.STOPPED
                self._current_run.current_step = f"Emergency Stopped: {reason}"
                self._current_run.end_time = time.time()
        self._write_stop_state(True, reason)
        self._audit("emergency_stop", metadata={"reason": reason})

    def reset_stop(self, authorized: bool = False) -> bool:
        """Explicitly clear the stop state. Requires deliberate authorization."""
        if not authorized:
            self._audit("recovery_denied", metadata={"reason": "not_authorized"})
            return False
        self._stop_token.reset()
        self._write_stop_state(False, None)
        self._audit("recovery", metadata={})
        return True

    # ------------------------------------------------------------------
    # Cumulative paper-slot reservation (atomic, session-scoped)
    # ------------------------------------------------------------------
    def reserve_paper_slot(self) -> bool:
        """Atomically reserve one paper slot. Returns False if the session cap is reached."""
        exceeded = False
        with self._run_lock:
            if self._cumulative_papers_saved >= self.SESSION_MAX_PAPERS:
                exceeded = True
            else:
                self._cumulative_papers_saved += 1
        if exceeded:
            self._audit("paper_limit_reached", metadata={"limit": self.SESSION_MAX_PAPERS})
            return False
        return True

    def release_paper_slot(self) -> None:
        """Release a previously reserved slot (e.g., when insertion fails)."""
        with self._run_lock:
            if self._cumulative_papers_saved > 0:
                self._cumulative_papers_saved -= 1

    # ------------------------------------------------------------------
    # Tool allowlist (default-deny)
    # ------------------------------------------------------------------
    def authorize_tool(self, tool_name: str) -> bool:
        """Authorize a tool invocation. Raises ToolDeniedError for unknown tools."""
        if tool_name not in self.ALLOWED_TOOLS:
            self._audit("tool_denied", metadata={"tool": tool_name})
            raise ToolDeniedError(f"Tool '{tool_name}' is not authorized.")
        return True

    # ------------------------------------------------------------------
    # Limits
    # ------------------------------------------------------------------
    def clamp_max_papers(self, requested_max: Optional[int]) -> int:
        """Clamp paper batch size within bounded autonomy limits (1 to 10)."""
        if requested_max is None:
            return self.DEFAULT_MAX_PAPERS
        return max(1, min(int(requested_max), self.ABSOLUTE_MAX_PAPERS))