"""ScholarFlow Web Server.

Serves the exact Google Stitch research dashboard HTML/Tailwind screens
and provides a REST API powering all 7 screens connected to SQLite and the Autonomous Orchestrator.
"""

import json
import os
import sys
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict

# Ensure root directory is in sys.path
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from dotenv import load_dotenv
load_dotenv()

# Configure a stable, app-root-relative stop-state path unless explicitly overridden.
if not os.getenv("SCHOLARFLOW_STATE_PATH"):
    os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "scholarflow_state", "stop.flag"
    )

from agent.controller import SafetyController, AgentStatus
from agent.orchestrator import ScholarOrchestrator
from db.init_db import initialize_database
import db.repository as repo
from tools.planner_tool import schedule_reading_task

# Initialize database and agent singletons
initialize_database()
GLOBAL_SAFETY_CONTROLLER = SafetyController()
GLOBAL_ORCHESTRATOR = ScholarOrchestrator(controller=GLOBAL_SAFETY_CONTROLLER)

WEB_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "web"))


class ScholarFlowRequestHandler(SimpleHTTPRequestHandler):
    """HTTP Request Handler delivering Stitch screens and backend JSON APIs."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def _send_json_response(self, data: Any, status_code: int = 200):
        body = json.dumps(data, default=str).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> Dict[str, Any]:
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length > 0:
            raw_body = self.rfile.read(content_length).decode("utf-8")
            try:
                return json.loads(raw_body)
            except Exception:
                return {}
        return {}

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        # Root route redirects to dashboard
        if path == "/" or path == "/index.html":
            self.send_response(302)
            self.send_header("Location", "/dashboard.html")
            self.end_headers()
            return

        # API: System and Library Statistics
        if path == "/api/stats":
            papers = repo.list_papers(limit=500)
            analyzed = [p for p in papers if p.get("status") == "analyzed"]
            plans = repo.list_reading_plans()
            completed_plans = [p for p in plans if p.get("plan_status") == "completed"]
            briefs = repo.list_weekly_briefs(limit=50)

            stats = {
                "total_papers": len(papers),
                "analyzed_papers": len(analyzed),
                "total_plans": len(plans),
                "completed_plans": len(completed_plans),
                "total_briefs": len(briefs),
                "agent_status": GLOBAL_SAFETY_CONTROLLER.get_current_metrics().status.value if GLOBAL_SAFETY_CONTROLLER.get_current_metrics() else "IDLE",
            }
            return self._send_json_response(stats)

        # API: List Papers
        if path == "/api/papers":
            status = query.get("status", [None])[0]
            search = query.get("search", [None])[0]
            papers = repo.list_papers(status=status, search_query=search, limit=100)
            return self._send_json_response(papers)

        # API: Single Paper Details
        if path.startswith("/api/papers/"):
            try:
                paper_id = int(path.split("/")[-1])
                paper = repo.get_paper_by_id(paper_id)
                if not paper:
                    return self._send_json_response({"error": "Paper not found"}, 404)
                analysis = repo.get_analysis_by_paper_id(paper_id)
                paper_dict = dict(paper)
                paper_dict["analysis"] = dict(analysis) if analysis else None
                return self._send_json_response(paper_dict)
            except Exception as exc:
                return self._send_json_response({"error": str(exc)}, 400)

        # API: Reading Plans
        if path == "/api/reading-plans":
            plans = repo.list_reading_plans()
            return self._send_json_response(plans)

        # API: Weekly Briefs
        if path == "/api/weekly-briefs":
            briefs = repo.list_weekly_briefs(limit=20)
            return self._send_json_response(briefs)

        # API: Agent Telemetry & Logs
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

        # Static files and HTML views
        return super().do_GET()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        body = self._read_json_body()

        # API: Run Discovery Workflow
        if path == "/api/workflows/discovery":
            topic = body.get("topic", "Autonomous AI Agents")
            categories = body.get("categories", ["cs.AI", "cs.CL"])
            max_papers = int(body.get("max_papers", 5))

            try:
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
            except Exception as exc:
                return self._send_json_response({"error": str(exc)}, 500)

        # API: Run Analysis Workflow
        if path == "/api/workflows/analysis":
            paper_id = body.get("paper_id")
            max_papers = int(body.get("max_papers", 5))
            try:
                metrics = GLOBAL_ORCHESTRATOR.run_analysis_workflow(
                    paper_id=int(paper_id) if paper_id else None,
                    max_papers=max_papers,
                )
                return self._send_json_response({
                    "status": metrics.status.value,
                    "analyses_completed": metrics.analyses_completed,
                    "errors": metrics.errors_encountered,
                })
            except Exception as exc:
                return self._send_json_response({"error": str(exc)}, 500)

        # API: Run Weekly Brief Workflow
        if path == "/api/workflows/brief":
            try:
                metrics = GLOBAL_ORCHESTRATOR.run_weekly_brief_workflow()
                return self._send_json_response({
                    "status": metrics.status.value,
                    "errors": metrics.errors_encountered,
                })
            except Exception as exc:
                return self._send_json_response({"error": str(exc)}, 500)

        # API: Emergency STOP Kill Switch
        if path == "/api/agent/stop":
            reason = body.get("reason", "Emergency STOP triggered from Web UI")
            GLOBAL_SAFETY_CONTROLLER.emergency_stop(reason)
            return self._send_json_response({
                "status": "STOPPED",
                "message": "Emergency STOP requested. Ongoing actions aborted gracefully.",
            })

        # API: Explicit Emergency Recovery (requires deliberate confirmation)
        if path == "/api/agent/reset":
            if body.get("confirm") is not True:
                return self._send_json_response(
                    {"error": "Explicit confirmation required to clear the emergency stop."}, 400
                )
            GLOBAL_SAFETY_CONTROLLER.reset_stop(authorized=True)
            return self._send_json_response({
                "status": "RECOVERED",
                "message": "Emergency stop cleared by explicit confirmed action.",
            })

        # API: Toggle Star / Favorite
        if path.startswith("/api/papers/") and path.endswith("/favorite"):
            try:
                paper_id = int(path.split("/")[-2])
                is_fav = bool(body.get("is_favorite", True))
                success = repo.toggle_paper_favorite(paper_id, is_fav)
                return self._send_json_response({"success": success, "is_favorite": is_fav})
            except Exception as exc:
                return self._send_json_response({"error": str(exc)}, 400)

        # API: Create Reading Plan
        if path == "/api/reading-plans":
            try:
                paper_id = int(body["paper_id"])
                scheduled_date = body.get("scheduled_date", "2026-12-01")
                priority = body.get("priority", "medium")
                estimated_minutes = int(body.get("estimated_minutes", 30))
                notes = body.get("notes")
                task = schedule_reading_task(
                    paper_id=paper_id,
                    scheduled_date=scheduled_date,
                    priority=priority,
                    estimated_minutes=estimated_minutes,
                    notes=notes,
                )
                return self._send_json_response(task.dict())
            except Exception as exc:
                return self._send_json_response({"error": str(exc)}, 400)

        return self._send_json_response({"error": "Route not found"}, 404)


def run_server(port: int = 8080):
    server = ThreadingHTTPServer(("0.0.0.0", port), ScholarFlowRequestHandler)
    print(f"ScholarFlow Stitch UI Server running at: http://localhost:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down ScholarFlow server.")
        server.server_close()


if __name__ == "__main__":
    port_arg = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    run_server(port_arg)
