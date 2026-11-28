"""ScholarFlow Web Server.

Serves the exact Google Stitch research dashboard HTML/Tailwind screens
and provides a REST API powering all 7 screens connected to SQLite and the Autonomous Orchestrator.
"""

import json
import os
import sys
import traceback
import urllib.parse
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional

# Ensure root directory is in sys.path
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from dotenv import load_dotenv
load_dotenv()

# Configure a stable, app-root-relative stop-state path unless explicitly overridden.
if not os.getenv("SCHOLARFLOW_STATE_PATH"):
    os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "scholarflow_state", "stop.flag"
    )

from agent.controller import SafetyController, AgentStatus, WorkflowBusyError
from agent.orchestrator import ScholarOrchestrator
from db.init_db import initialize_database
import db.repository as repo
from tools.planner_tool import schedule_reading_task

# Initialize database and agent singletons
initialize_database()
GLOBAL_SAFETY_CONTROLLER = SafetyController()
GLOBAL_ORCHESTRATOR = ScholarOrchestrator(controller=GLOBAL_SAFETY_CONTROLLER)

WEB_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "web"))

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080
MAX_JSON_BODY_BYTES = 64 * 1024

PAPER_STATUSES = frozenset({"unread", "reading", "analyzed", "archived", "quarantined"})
PLAN_PRIORITIES = frozenset({"low", "medium", "high"})
PLAN_STATUSES = frozenset({"pending", "in_progress", "completed"})


class ApiValidationError(Exception):
    """Safe, client-facing request validation failure."""

    def __init__(
        self,
        code: str,
        message: str,
        status: int = 400,
        details: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details or {}


def resolve_host() -> str:
    """Return the configured bind host, defaulting to localhost only."""
    return os.getenv("SCHOLARFLOW_HOST", DEFAULT_HOST)


def resolve_port(value: Optional[Any] = None) -> int:
    """Return the configured port from an explicit value or environment."""
    if value is not None:
        return int(value)
    raw_port = os.getenv("SCHOLARFLOW_PORT")
    if raw_port:
        return int(raw_port)
    return DEFAULT_PORT


class ScholarFlowRequestHandler(SimpleHTTPRequestHandler):
    """HTTP Request Handler delivering Stitch screens and backend JSON APIs."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def _send_json_response(self, data: Any, status_code: int = 200):
        body = json.dumps(data, default=str).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_error(
        self,
        status: int,
        code: str,
        message: str,
        details: Optional[Dict[str, Any]] = None,
    ):
        payload: Dict[str, Any] = {"error": message, "code": code}
        if details:
            payload["details"] = details
        self._send_json_response(payload, status)

    def _send_validation_error(self, exc: ApiValidationError):
        self._send_error(exc.status, exc.code, exc.message, exc.details)

    @staticmethod
    def _log_exception():
        traceback.print_exc()

    @staticmethod
    def _require_int(
        value: Any,
        field: str,
        minimum: Optional[int] = 1,
        maximum: Optional[int] = None,
    ) -> int:
        if isinstance(value, bool):
            raise ApiValidationError(
                "invalid_integer",
                f"Field '{field}' must be an integer.",
                details={"field": field, "value_type": type(value).__name__},
            )
        if isinstance(value, float) and not value.is_integer():
            raise ApiValidationError(
                "invalid_integer",
                f"Field '{field}' must be an integer.",
                details={"field": field, "value_type": type(value).__name__},
            )
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            raise ApiValidationError(
                "invalid_integer",
                f"Field '{field}' must be an integer.",
                details={"field": field, "value_type": type(value).__name__},
            )
        if minimum is not None and parsed < minimum:
            raise ApiValidationError(
                "invalid_integer",
                f"Field '{field}' must be at least {minimum}.",
                details={"field": field, "minimum": minimum},
            )
        if maximum is not None and parsed > maximum:
            raise ApiValidationError(
                "invalid_integer",
                f"Field '{field}' must be at most {maximum}.",
                details={"field": field, "maximum": maximum},
            )
        return parsed

    @staticmethod
    def _require_string(
        value: Any,
        field: str,
        max_length: int,
        allow_empty: bool = False,
        default: Optional[str] = None,
    ) -> Optional[str]:
        if value is None:
            return default
        if not isinstance(value, str):
            raise ApiValidationError(
                "invalid_string",
                f"Field '{field}' must be a string.",
                details={"field": field, "value_type": type(value).__name__},
            )
        cleaned = value.strip()
        if not allow_empty and not cleaned:
            raise ApiValidationError(
                "invalid_string",
                f"Field '{field}' must not be empty.",
                details={"field": field},
            )
        if len(cleaned) > max_length:
            raise ApiValidationError(
                "invalid_string",
                f"Field '{field}' exceeds maximum length of {max_length}.",
                details={"field": field, "max_length": max_length},
            )
        return cleaned

    @staticmethod
    def _require_choice(value: Any, field: str, choices: frozenset) -> str:
        if not isinstance(value, str) or value not in choices:
            raise ApiValidationError(
                "invalid_choice",
                f"Field '{field}' must be one of: {', '.join(sorted(choices))}.",
                details={"field": field, "allowed": sorted(choices)},
            )
        return value

    @staticmethod
    def _require_date(value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise ApiValidationError(
                "invalid_date",
                f"Field '{field}' must be a date in YYYY-MM-DD format.",
                details={"field": field, "value_type": type(value).__name__},
            )
        try:
            parsed = datetime.strptime(value.strip(), "%Y-%m-%d").date()
        except ValueError:
            raise ApiValidationError(
                "invalid_date",
                f"Field '{field}' must be a valid date in YYYY-MM-DD format.",
                details={"field": field},
            )
        return parsed.isoformat()

    @staticmethod
    def _require_bool(value: Any, field: str, default: Optional[bool] = None) -> bool:
        if value is None:
            return default  # type: ignore[return-value]
        if not isinstance(value, bool):
            raise ApiValidationError(
                "invalid_boolean",
                f"Field '{field}' must be a boolean.",
                details={"field": field, "value_type": type(value).__name__},
            )
        return value

    @staticmethod
    def _require_max_papers(value: Any) -> int:
        return ScholarFlowRequestHandler._require_int(
            value, "max_papers", minimum=1, maximum=10
        )

    @staticmethod
    def _require_paper_id(value: Any, field: str = "paper_id") -> int:
        return ScholarFlowRequestHandler._require_int(value, field, minimum=1)

    @staticmethod
    def _require_categories(value: Any) -> list:
        if value is None:
            return ["cs.AI", "cs.CL"]
        if not isinstance(value, list):
            raise ApiValidationError(
                "invalid_categories",
                "Field 'categories' must be a list of strings.",
                details={"field": "categories", "value_type": type(value).__name__},
            )
        if len(value) > 10:
            raise ApiValidationError(
                "invalid_categories",
                "Field 'categories' must contain at most 10 entries.",
                details={"field": "categories", "max_items": 10},
            )
        cleaned = []
        for item in value:
            if not isinstance(item, str) or len(item.strip()) > 50:
                raise ApiValidationError(
                    "invalid_categories",
                    "Field 'categories' entries must be strings of at most 50 characters.",
                    details={"field": "categories", "max_length": 50},
                )
            cleaned.append(item.strip())
        return cleaned

    def _read_json_body(self) -> Dict[str, Any]:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            return {}
        try:
            content_length = int(raw_length)
        except (TypeError, ValueError):
            raise ApiValidationError(
                "invalid_content_length",
                "Invalid Content-Length header.",
                details={"field": "Content-Length"},
            )
        if content_length < 0:
            raise ApiValidationError(
                "invalid_content_length",
                "Invalid Content-Length header.",
                details={"field": "Content-Length"},
            )
        if content_length > MAX_JSON_BODY_BYTES:
            raise ApiValidationError(
                "body_too_large",
                f"Request body exceeds maximum size of {MAX_JSON_BODY_BYTES} bytes.",
                status=413,
                details={"max_bytes": MAX_JSON_BODY_BYTES},
            )
        if content_length == 0:
            return {}

        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise ApiValidationError(
                "invalid_content_type",
                "Content-Type must be application/json for non-empty request bodies.",
                details={"content_type": content_type or "missing"},
            )

        try:
            raw_body = self.rfile.read(content_length).decode("utf-8")
        except UnicodeDecodeError:
            raise ApiValidationError("invalid_json", "Request body must be valid UTF-8 JSON.")
        try:
            data = json.loads(raw_body)
        except json.JSONDecodeError:
            raise ApiValidationError("invalid_json", "Request body must be valid JSON.")
        if not isinstance(data, dict):
            raise ApiValidationError(
                "invalid_body",
                "JSON request body must be an object.",
                details={"actual_type": type(data).__name__},
            )
        return data

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/" or path == "/index.html":
            self.send_response(302)
            self.send_header("Location", "/dashboard.html")
            self.end_headers()
            return

        if path == "/api" or path.startswith("/api/"):
            try:
                self._handle_get_api(path, query)
            except ApiValidationError as exc:
                self._send_validation_error(exc)
            except Exception:
                self._log_exception()
                self._send_error(500, "internal_error", "Internal server error.")
            return

        return super().do_GET()

    def _handle_get_api(self, path: str, query: Dict[str, list]):
        if path == "/api/stats":
            total_papers = repo.count_papers()
            analyzed_papers = repo.count_papers(status="analyzed")
            total_plans = repo.count_reading_plans()
            completed_plans = repo.count_reading_plans(status="completed")
            total_briefs = repo.count_weekly_briefs()

            stats = {
                "total_papers": total_papers,
                "analyzed_papers": analyzed_papers,
                "total_plans": total_plans,
                "completed_plans": completed_plans,
                "total_briefs": total_briefs,
                "agent_status": GLOBAL_SAFETY_CONTROLLER.get_current_metrics().status.value if GLOBAL_SAFETY_CONTROLLER.get_current_metrics() else "IDLE",
            }
            return self._send_json_response(stats)

        if path == "/api/papers":
            status = query.get("status", [None])[0]
            search = query.get("search", [None])[0]
            if status is not None:
                status = self._require_choice(status, "status", PAPER_STATUSES)
            if search is not None:
                search = self._require_string(
                    search, "search", max_length=200, allow_empty=True, default=""
                ) or ""
            papers = repo.list_papers(status=status, search_query=search, limit=100)
            return self._send_json_response(papers)

        if path.startswith("/api/papers/"):
            paper_id = self._require_paper_id(path.split("/")[-1])
            paper = repo.get_paper_by_id(paper_id)
            if not paper:
                return self._send_error(404, "paper_not_found", "Paper not found.")
            analysis = repo.get_analysis_by_paper_id(paper_id)
            paper_dict = dict(paper)
            paper_dict["analysis"] = dict(analysis) if analysis else None
            return self._send_json_response(paper_dict)

        if path == "/api/reading-plans":
            plans = repo.list_reading_plans()
            return self._send_json_response(plans)

        if path == "/api/weekly-briefs":
            briefs = repo.list_weekly_briefs(limit=20)
            return self._send_json_response(briefs)

        if path == "/api/agent/status":
            metrics = GLOBAL_SAFETY_CONTROLLER.get_current_metrics()
            logs = repo.list_agent_logs(limit=50)
            return self._send_json_response({
                "status": metrics.status.value if metrics else "IDLE",
                "current_step": metrics.current_step if metrics else "Ready",
                "is_busy": GLOBAL_SAFETY_CONTROLLER.is_busy(),
                "metrics": {
                    "papers_fetched": metrics.papers_fetched if metrics else 0,
                    "papers_saved": metrics.papers_saved if metrics else 0,
                    "duplicates_skipped": metrics.duplicates_skipped if metrics else 0,
                    "analyses_completed": metrics.analyses_completed if metrics else 0,
                    "errors": metrics.errors_encountered if metrics else [],
                },
                "logs": logs,
            })

        return self._send_error(404, "route_not_found", "Route not found.")

    def do_POST(self):
        try:
            self._handle_post()
        except ApiValidationError as exc:
            self._send_validation_error(exc)
        except WorkflowBusyError as exc:
            self._send_error(409, "workflow_busy", "Another workflow is currently running.", details={"reason": str(exc)})
        except Exception:
            self._log_exception()
            self._send_error(500, "internal_error", "Internal server error.")

    def _handle_post(self):
        path = urllib.parse.urlparse(self.path).path
        body = self._read_json_body()

        if path == "/api/workflows/discovery":
            topic = self._require_string(
                body.get("topic", "Autonomous AI Agents"),
                "topic",
                max_length=500,
                default="Autonomous AI Agents",
            )
            categories = self._require_categories(body.get("categories"))
            max_papers = self._require_max_papers(body.get("max_papers", 5))

            metrics = GLOBAL_ORCHESTRATOR.run_discovery_workflow(
                topic=topic,
                categories=categories,
                max_papers=max_papers,
            )
            return self._send_json_response({
                "status": metrics.status.value,
                "papers_fetched": metrics.papers_fetched,
                "papers_saved": metrics.papers_saved,
                "duplicates_skipped": metrics.duplicates_skipped,
                "uncertain_flagged": metrics.uncertain_flagged,
                "errors": metrics.errors_encountered,
            })

        if path == "/api/workflows/analysis":
            paper_id = body.get("paper_id")
            if paper_id is not None:
                paper_id = self._require_paper_id(paper_id)
            max_papers = self._require_max_papers(body.get("max_papers", 5))

            metrics = GLOBAL_ORCHESTRATOR.run_analysis_workflow(
                paper_id=paper_id,
                max_papers=max_papers,
            )
            return self._send_json_response({
                "status": metrics.status.value,
                "analyses_completed": metrics.analyses_completed,
                "errors": metrics.errors_encountered,
            })

        if path == "/api/workflows/brief":
            week_start = None
            week_end = None
            if "week_start" in body:
                week_start = self._require_date(body.get("week_start"), "week_start")
            if "week_end" in body:
                week_end = self._require_date(body.get("week_end"), "week_end")
            if week_start and week_end and week_start > week_end:
                raise ApiValidationError(
                    "invalid_date_range",
                    "Field 'week_start' must be on or before 'week_end'.",
                    details={"week_start": week_start, "week_end": week_end},
                )
            metrics = GLOBAL_ORCHESTRATOR.run_weekly_brief_workflow(
                week_start=week_start,
                week_end=week_end,
            )
            return self._send_json_response({
                "status": metrics.status.value,
                "errors": metrics.errors_encountered,
            })

        if path == "/api/agent/stop":
            reason = self._require_string(
                body.get("reason", "Emergency STOP triggered from Web UI"),
                "reason",
                max_length=500,
                default="Emergency STOP triggered from Web UI",
            )
            GLOBAL_SAFETY_CONTROLLER.emergency_stop(reason)
            return self._send_json_response({
                "status": "STOPPED",
                "message": "Emergency STOP requested. Ongoing actions aborted gracefully.",
            })

        if path == "/api/agent/reset":
            if body.get("confirm") is not True:
                raise ApiValidationError(
                    "confirmation_required",
                    "Explicit confirmation required to clear the emergency stop.",
                    details={"field": "confirm", "expected": True},
                )
            GLOBAL_SAFETY_CONTROLLER.reset_stop(authorized=True)
            return self._send_json_response({
                "status": "RECOVERED",
                "message": "Emergency stop cleared by explicit confirmed action.",
            })

        if path.startswith("/api/papers/") and path.endswith("/favorite"):
            paper_id = self._require_paper_id(path.split("/")[-2])
            is_fav = self._require_bool(body.get("is_favorite", True), "is_favorite", default=True)
            if repo.get_paper_by_id(paper_id) is None:
                return self._send_error(404, "paper_not_found", "Paper not found.")
            success = repo.toggle_paper_favorite(paper_id, is_fav)
            return self._send_json_response({"success": success, "is_favorite": is_fav})

        if path.startswith("/api/papers/") and path.endswith("/status"):
            paper_id = self._require_paper_id(path.split("/")[-2])
            status = self._require_choice(body.get("status"), "status", PAPER_STATUSES)
            if status == "quarantined":
                if repo.get_paper_by_id(paper_id) is None:
                    return self._send_error(404, "paper_not_found", "Paper not found.")
                return self._send_error(
                    403,
                    "protected_status",
                    "The 'quarantined' status is system-managed and cannot be set through this endpoint.",
                    details={"status": status, "reason": "system_managed_status"},
                )
            outcome = repo.update_paper_status_unless_quarantined(paper_id, status)
            if outcome == "not_found":
                return self._send_error(404, "paper_not_found", "Paper not found.")
            if outcome == "protected":
                return self._send_error(
                    403,
                    "protected_status",
                    "Quarantined papers are protected and cannot be changed through this endpoint.",
                    details={"status": status, "reason": "paper_is_quarantined"},
                )
            return self._send_json_response({"success": True, "paper_id": paper_id, "status": status})

        if path.startswith("/api/reading-plans/") and path.endswith("/status"):
            plan_id = self._require_paper_id(path.split("/")[-2], field="plan_id")
            status = self._require_choice(body.get("status"), "status", PLAN_STATUSES)
            progress_percent = None
            if "progress_percent" in body:
                progress_percent = self._require_int(
                    body.get("progress_percent"), "progress_percent", minimum=0, maximum=100
                )
            notes = None
            if "notes" in body:
                notes = self._require_string(
                    body.get("notes"), "notes", max_length=5000, allow_empty=True, default=None
                )
            success = repo.update_reading_plan_status(
                plan_id, status, progress_percent=progress_percent, notes=notes
            )
            if not success:
                return self._send_error(
                    404, "reading_plan_not_found", "Reading plan not found."
                )
            return self._send_json_response({"success": True, "plan_id": plan_id, "status": status})

        if path == "/api/reading-plans":
            paper_id = self._require_paper_id(body.get("paper_id"))
            scheduled_date = self._require_date(
                body.get("scheduled_date", datetime.now().date().isoformat()), "scheduled_date"
            )
            priority = self._require_choice(
                body.get("priority", "medium"), "priority", PLAN_PRIORITIES
            )
            estimated_minutes = self._require_int(
                body.get("estimated_minutes", 30),
                "estimated_minutes",
                minimum=1,
                maximum=240,
            )
            notes = self._require_string(
                body.get("notes"), "notes", max_length=5000, allow_empty=True, default=None
            )
            try:
                task = schedule_reading_task(
                    paper_id=paper_id,
                    scheduled_date=scheduled_date,
                    priority=priority,
                    estimated_minutes=estimated_minutes,
                    notes=notes,
                )
            except ValueError:
                raise ApiValidationError(
                    "invalid_reading_plan",
                    "Invalid reading plan request.",
                    details={"field": "paper_id", "reason": "paper does not exist or input is invalid"},
                )
            return self._send_json_response(task.dict())

        return self._send_error(404, "route_not_found", "Route not found.")


def run_server(port: int = DEFAULT_PORT, host: Optional[str] = None):
    resolved_host = host or resolve_host()
    server = ThreadingHTTPServer((resolved_host, port), ScholarFlowRequestHandler)
    display_host = "127.0.0.1" if resolved_host in {"0.0.0.0", "::"} else resolved_host
    print(f"ScholarFlow Stitch UI Server running at: http://{display_host}:{port}")
    if resolved_host not in {"127.0.0.1", "localhost", "::1"}:
        print(
            f"WARNING: server is bound to {resolved_host} and may be reachable from other hosts."
        )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down ScholarFlow server.")
        server.server_close()


if __name__ == "__main__":
    port_arg = resolve_port(sys.argv[1] if len(sys.argv) > 1 else None)
    run_server(port_arg)