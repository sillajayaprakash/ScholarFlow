"""ScholarFlow Web Server.

Serves the exact Google Stitch research dashboard HTML/Tailwind screens
and provides a REST API powering all 7 screens connected to SQLite and the Autonomous Orchestrator.
"""

import hmac
import json
import os
import sys
import threading
import time
import traceback
import urllib.parse
from collections import deque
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
DEFAULT_READING_PLANS_LIMIT = 200

# Socket/request timeout for accepted client connections (seconds). This bounds
# how long a slow or idle client may hold a connection open. It does NOT limit
# Gemini or research workflow execution time, which is governed separately.
SOCKET_TIMEOUT_SECONDS = 30

# Maximum number of concurrently active request handler threads. Excess
# connections are rejected promptly (503) instead of spawning unbounded threads.
MAX_CONCURRENT_HANDLERS = 32
# How long an incoming connection may wait for a free handler slot before being
# rejected. Kept short to avoid indefinite blocking and deadlocks.
CONCURRENCY_WAIT_SECONDS = 0.5
# Bounds on draining inbound bytes when rejecting an overloaded connection, so a
# continuously transmitting client cannot block the accept loop indefinitely.
MAX_DRAIN_BYTES = 64 * 1024
DRAIN_DEADLINE_SECONDS = 0.25

# ---------------------------------------------------------------------------
# Rate limiting (in-memory, single-process)
#
# Protects expensive workflow endpoints from repeated/accidental triggering.
# Limits are per client IP, use a monotonic clock, and are thread-safe.
# State is in-memory only: it resets when the server restarts and is NOT
# shared across multiple processes. Client identity is the socket peer IP
# (self.client_address); arbitrary proxy headers such as X-Forwarded-For are
# never trusted. No API keys, tokens, or request bodies are stored.
# ---------------------------------------------------------------------------
RATE_LIMITED_PATHS = frozenset(
    {"/api/workflows/discovery", "/api/workflows/analysis", "/api/workflows/brief"}
)
RATE_LIMIT_MAX_REQUESTS = 5
RATE_LIMIT_WINDOW_SECONDS = 60.0
RATE_LIMIT_MAX_TRACKED_IPS = 10000


class RateLimiter:
    """Thread-safe fixed-window-per-IP limiter backed by monotonic time."""

    def __init__(self, max_requests, window_seconds, clock=time.monotonic):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: Dict[str, deque] = {}

    def allow(self, key: str):
        """Return (allowed, retry_after_seconds). Records only the client key."""
        now = self._clock()
        with self._lock:
            bucket = self._hits.get(key)
            if bucket is None:
                bucket = deque()
                self._hits[key] = bucket
            cutoff = now - self.window_seconds
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (now - bucket[0])))
                return False, retry_after
            bucket.append(now)
            if len(self._hits) > RATE_LIMIT_MAX_TRACKED_IPS:
                for stale in [k for k, v in self._hits.items() if not v]:
                    del self._hits[stale]
            return True, 0


GLOBAL_RATE_LIMITER = RateLimiter(RATE_LIMIT_MAX_REQUESTS, RATE_LIMIT_WINDOW_SECONDS)

# ---------------------------------------------------------------------------
# HTTP security headers (applied centrally to every response)
# ---------------------------------------------------------------------------
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
}
CSP_REPORT_ONLY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdn.tailwindcss.com; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

PAPER_STATUSES = frozenset({"unread", "reading", "analyzed", "archived", "quarantined"})
PLAN_PRIORITIES = frozenset({"low", "medium", "high"})
PLAN_STATUSES = frozenset({"pending", "in_progress", "completed"})

# Authentication configuration
# SCHOLARFLOW_AUTH_MODE: "development" | "required" | unset
#   - "required": SCHOLARFLOW_API_KEY must be set; all /api/* routes require auth.
#   - "development": auth bypassed on loopback only; refuses non-loopback startup.
#   - unset: behaves like development on loopback; refuses non-loopback startup.
#   - any other value: startup is refused (never treated as development).
# SCHOLARFLOW_API_KEY: shared secret for required mode (never logged).
AUTH_MODES = frozenset({"development", "required"})


def _read_auth_config():
    """Read and normalize authentication settings from the environment."""
    mode = (os.getenv("SCHOLARFLOW_AUTH_MODE") or "").strip().lower() or None
    key = (os.getenv("SCHOLARFLOW_API_KEY") or "").strip() or None
    return mode, key


AUTH_MODE, API_KEY = _read_auth_config()
AUTH_ENABLED = AUTH_MODE == "required" and bool(API_KEY)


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


def _is_loopback(host: str) -> bool:
    """Return True if the host is a loopback address."""
    return host in {"127.0.0.1", "localhost", "::1"}


class ScholarFlowRequestHandler(SimpleHTTPRequestHandler):
    """HTTP Request Handler delivering Stitch screens and backend JSON APIs."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def setup(self):
        super().setup()
        try:
            self.connection.settimeout(SOCKET_TIMEOUT_SECONDS)
        except OSError:
            pass

    def log_error(self, format, *args):
        # Expected client timeouts/disconnects are not actionable; stay quiet.
        if "timed out" in str(format).lower():
            return
        super().log_error(format, *args)

    def _apply_security_headers(self):
        if getattr(self, "_sf_headers_done", False):
            return
        self._sf_headers_done = True
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.send_header("Content-Security-Policy-Report-Only", CSP_REPORT_ONLY)
        path = urllib.parse.urlparse(self.path).path
        if path == "/api" or path.startswith("/api/") or path == "/health":
            self.send_header("Cache-Control", "no-store")
        elif path == "/" or path.endswith(".html"):
            self.send_header("Cache-Control", "no-cache")

    def end_headers(self):
        self._apply_security_headers()
        super().end_headers()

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
    def _is_disconnect(error: BaseException) -> bool:
        return isinstance(
            error, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError)
        )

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

    def _validate_request_framing(self) -> bool:
        """Reject ambiguous/unsupported request framing before any body read.

        Returns True if framing is acceptable; otherwise sends a 400 error,
        marks the connection for close, and returns False. Runs before auth,
        rate limiting, body reading, and workflow execution.
        """
        transfer_encodings = self.headers.get_all("Transfer-Encoding") or []
        if transfer_encodings:
            self._send_framing_error(
                "invalid_transfer_encoding",
                "Transfer-Encoding is not supported.",
            )
            return False

        content_lengths = self.headers.get_all("Content-Length") or []
        if len(content_lengths) > 1:
            self._send_framing_error(
                "invalid_content_length",
                "Ambiguous Content-Length header.",
            )
            return False

        return True

    def _send_framing_error(self, code: str, message: str):
        self._send_error(400, code, message)
        self.close_connection = True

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

    def _send_unauthorized(self):
        """Send a 401 Unauthorized response without revealing key details."""
        self._send_error(401, "unauthorized", "Authentication required.")

    def _send_rate_limited(self, retry_after: int):
        body = json.dumps(
            {
                "error": "Rate limit exceeded. Try again later.",
                "code": "rate_limited",
                "details": {"retry_after_seconds": retry_after},
            }
        ).encode("utf-8")
        self.send_response(429)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Retry-After", str(retry_after))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _listening_port(self) -> int:
        try:
            return int(self.server.server_address[1])
        except (TypeError, ValueError, IndexError):
            return DEFAULT_PORT

    @staticmethod
    def _split_host_port(value: str):
        """Return (hostname, port_or_None) from a Host/Origin authority."""
        if value.startswith("["):
            end = value.find("]")
            if end == -1:
                return value, None
            host = value[1:end]
            rest = value[end + 1:]
            if rest.startswith(":"):
                return host, rest[1:]
            return host, None
        if ":" in value:
            host, _, port = value.partition(":")
            return host, port
        return value, None

    def _check_host(self) -> bool:
        raw = self.headers.get("Host")
        if raw is None or raw.strip() == "":
            self._send_error(421, "invalid_host", "Missing or invalid Host header.")
            return False
        hostname, port = self._split_host_port(raw.strip())
        hostname = hostname.lower()
        if hostname not in {"localhost", "127.0.0.1", "::1"}:
            self._send_error(421, "invalid_host", "Host is not allowed.")
            return False
        if port is not None and port != "":
            try:
                if int(port) != self._listening_port():
                    self._send_error(421, "invalid_host", "Host port is not allowed.")
                    return False
            except ValueError:
                self._send_error(421, "invalid_host", "Host port is invalid.")
                return False
        return True

    def _check_origin(self) -> bool:
        raw = self.headers.get("Origin")
        if raw is None:
            return True
        origin = raw.strip()
        if origin == "" or origin.lower() == "null":
            self._send_error(403, "invalid_origin", "Origin is not allowed.")
            return False
        parsed = urllib.parse.urlparse(origin)
        if parsed.scheme != "http" or not parsed.hostname:
            self._send_error(403, "invalid_origin", "Origin is not allowed.")
            return False
        host_header = self.headers.get("Host", "")
        req_host, req_port = self._split_host_port(host_header.strip())
        origin_port = parsed.port if parsed.port is not None else 80
        req_port_eff = int(req_port) if (req_port and req_port.isdigit()) else 80
        if parsed.hostname.lower() != req_host.lower() or origin_port != req_port_eff:
            self._send_error(403, "invalid_origin", "Origin does not match Host.")
            return False
        return True

    def _check_auth(self) -> bool:
        """Check API authentication for /api/* routes.

        Returns True if the request is authorized, False if a 401 response
        was already sent.
        """
        # Development (explicit or default) bypasses auth. run_server only
        # permits this on loopback; non-loopback startup is refused.
        if AUTH_MODE is None or AUTH_MODE == "development":
            return True

        # Required mode - or any unexpected mode - fails closed when the key
        # is not configured.
        if not AUTH_ENABLED:
            self._send_unauthorized()
            return False

        auth_header = self.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            self._send_unauthorized()
            return False

        token = auth_header[len("Bearer "):]
        if not token or not hmac.compare_digest(token, API_KEY or ""):
            self._send_unauthorized()
            return False

        return True

    def do_GET(self):
        if not self._check_host():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/" or path == "/index.html":
            self.send_response(302)
            self.send_header("Location", "/dashboard.html")
            self.end_headers()
            return

        if path == "/api" or path.startswith("/api/"):
            if not self._check_auth():
                return
            try:
                self._handle_get_api(path, query)
            except ApiValidationError as exc:
                self._send_validation_error(exc)
            except Exception as error:
                if self._is_disconnect(error):
                    return
                self._log_exception()
                self._send_error(500, "internal_error", "Internal server error.")
            return

        if path == "/health":
            self._send_json_response({"status": "ok", "service": "ScholarFlow"})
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
            plans = repo.list_reading_plans(limit=DEFAULT_READING_PLANS_LIMIT)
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
        if not self._validate_request_framing():
            return
        if not self._check_host():
            return
        if not self._check_origin():
            return
        if not self._check_auth():
            return
        path = urllib.parse.urlparse(self.path).path
        if path in RATE_LIMITED_PATHS:
            allowed, retry_after = GLOBAL_RATE_LIMITER.allow(self.client_address[0])
            if not allowed:
                self._send_rate_limited(retry_after)
                return
        try:
            self._handle_post()
        except ApiValidationError as exc:
            self._send_validation_error(exc)
        except WorkflowBusyError as exc:
            self._send_error(409, "workflow_busy", "Another workflow is currently running.", details={"reason": str(exc)})
        except Exception as error:
            if self._is_disconnect(error):
                return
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


class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer with a fixed ceiling on concurrent handler threads.

    A bounded semaphore caps active handlers at MAX_CONCURRENT_HANDLERS. When the
    cap is reached, new connections are rejected promptly with a 503 response
    (no extra thread is spawned) rather than blocking indefinitely or growing an
    unbounded thread/queue. Slots are released when a handler finishes. Daemon
    threads are used so shutdown never blocks on in-flight handlers.
    """

    daemon_threads = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._handler_slots = threading.BoundedSemaphore(MAX_CONCURRENT_HANDLERS)

    def process_request(self, request, client_address):
        if not self._handler_slots.acquire(timeout=CONCURRENCY_WAIT_SECONDS):
            self._reject_overloaded(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._handler_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._handler_slots.release()

    @staticmethod
    def _drain_inbound(request):
        """Drain unread inbound bytes with a hard byte cap and overall deadline.

        Stops on any of: byte limit, overall deadline, disconnect, or socket
        error. The deadline is absolute (not a resettable idle timeout), so a
        client that keeps sending cannot extend the drain.
        """
        deadline = time.monotonic() + DRAIN_DEADLINE_SECONDS
        drained = 0
        while drained < MAX_DRAIN_BYTES:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                request.settimeout(min(0.05, remaining))
                chunk = request.recv(65536)
            except OSError:
                break
            if not chunk:
                break
            drained += len(chunk)
        return drained

    @classmethod
    def _reject_overloaded(cls, request):
        body = b'{"error":"Server busy. Please retry.","code":"server_busy","details":{}}'
        try:
            request.sendall(
                b"HTTP/1.1 503 Service Unavailable\r\n"
                b"Content-Type: application/json\r\n"
                b"Content-Length: " + str(len(body)).encode() + b"\r\n"
                b"Retry-After: 1\r\n"
                b"Connection: close\r\n\r\n" + body
            )
            # Drain any unread inbound bytes so the close is graceful (avoids a
            # TCP reset on platforms that RST when closing with pending input).
            cls._drain_inbound(request)
        except OSError:
            pass
        finally:
            try:
                request.close()
            except OSError:
                pass


# Use the bounded server as the module-level ThreadingHTTPServer so existing
# references (and tests that patch sf.ThreadingHTTPServer) get the bounded
# implementation while keeping a single patchable name.
ThreadingHTTPServer = BoundedThreadingHTTPServer


def run_server(port: int = DEFAULT_PORT, host: Optional[str] = None):
    resolved_host = host or resolve_host()

    # Validate authentication configuration before starting the server.
    if AUTH_MODE not in AUTH_MODES and AUTH_MODE is not None:
        print(
            "ERROR: Unsupported SCHOLARFLOW_AUTH_MODE. "
            "Use 'development' or 'required'."
        )
        sys.exit(1)
    elif AUTH_MODE == "required":
        if not API_KEY:
            print(
                "ERROR: SCHOLARFLOW_API_KEY is required when "
                "SCHOLARFLOW_AUTH_MODE=required."
            )
            sys.exit(1)
        print("Authentication mode: required (API key enforced).")
    else:
        # development or unspecified: loopback binding is mandatory.
        if not _is_loopback(resolved_host):
            mode_label = AUTH_MODE or "default"
            print(
                "ERROR: %s auth mode requires loopback binding "
                "(127.0.0.1 or ::1), got: %s" % (mode_label, resolved_host)
            )
            sys.exit(1)
        mode_label = (
            "development mode"
            if AUTH_MODE == "development"
            else "default development mode"
        )
        print("WARNING: API authentication is disabled (%s)." % mode_label)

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