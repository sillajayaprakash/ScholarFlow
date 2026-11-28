"""Autonomous Workflow Orchestrator for ScholarFlow.

Executes bounded, observable, and interruptible research workflows:
1. Discovery Workflow:
   - Queries arXiv via tools/arxiv_tool.py.
   - Evaluates each paper for duplicates via tools/dedup_tool.py.
   - Saves verified new papers to SQLite via db.repository.
   - Flags uncertain duplicates for review.
   - Enforces batch limits, cumulative session limits, and step limits.
   - Authorizes every tool via the SafetyController and checks cancellation
     before and after each tool invocation.

2. Analysis Workflow:
   - Retrieves eligible unanalyzed papers from SQLite.
   - Sanitizes untrusted abstract text via tools/sanitizer_tool.py.
   - Invokes Gemini via tools/analysis_tool.py.
   - Saves verified structured analysis to SQLite.
   - Isolates individual paper failures so one failure doesn't abort the run.

3. Weekly Brief Workflow:
   - Aggregates weekly library literature and analyses.
   - Synthesizes grounded markdown brief via tools/brief_tool.py.
   - Persists brief to SQLite.

All activities and errors are logged to the `agent_logs` SQLite table.
UI-agnostic: Designed to be easily monitored and controlled by Streamlit or CLI.
"""

import time
from typing import Any, Dict, List, Optional

import db.repository as repo
from agent.controller import (
    AgentStatus,
    ControllerStoppedError,
    RunMetrics,
    SafetyController,
    ToolDeniedError,
)
from tools.arxiv_tool import search_arxiv
from tools.dedup_tool import check_paper_duplicate, DedupDecisionType
from tools.sanitizer_tool import sanitize_paper_content
from tools.analysis_tool import analyze_paper_text
from tools.brief_tool import generate_weekly_brief


class ScholarOrchestrator:
    """Orchestrates autonomous research workflows under strict safety controller guardrails."""

    def __init__(self, controller: Optional[SafetyController] = None, db_path: Optional[str] = None):
        self.controller = controller or SafetyController()
        self.db_path = db_path

    def _log_agent_action(
        self,
        run_id: str,
        event_type: str,
        tool_name: str,
        message: str,
        status: str,
        input_summary: Optional[str] = None,
        output_summary: Optional[str] = None,
        duration_ms: int = 0,
    ) -> None:
        """Persist structured agent execution log to SQLite and in-memory run metrics."""
        try:
            repo.insert_agent_log(
                run_id=run_id,
                event_type=event_type,
                tool_name=tool_name,
                message=message,
                status=status,
                input_summary=input_summary,
                output_summary=output_summary,
                duration_ms=duration_ms,
                db_path=self.db_path,
            )
        except Exception:
            # Prevent database logging failures from crashing the agent
            pass

        # Record into active run metrics
        metrics = self.controller.get_current_metrics()
        if metrics and metrics.run_id == run_id:
            metrics.step_logs.append({
                "timestamp": time.time(),
                "event_type": event_type,
                "tool_name": tool_name,
                "message": message,
                "status": status,
                "duration_ms": duration_ms,
            })

    def _rejected_metrics(self, workflow_type: str) -> RunMetrics:
        """Build a STOPPED metrics result when start_run is rejected (fail closed)."""
        self._log_agent_action(
            run_id="run_rejected",
            event_type="start_rejected",
            tool_name="SafetyController",
            message="Workflow rejected: controller is stopped.",
            status="cancelled",
        )
        return RunMetrics(
            run_id="run_rejected",
            workflow_type=workflow_type,
            status=AgentStatus.STOPPED,
            current_step="Rejected: controller stopped",
        )

    def _limit_reached(self, metrics: RunMetrics, run_id: str, step_name: str) -> RunMetrics:
        """Finalize a run as LIMIT_REACHED without converting it to FAILED/COMPLETED."""
        self._log_agent_action(
            run_id=run_id,
            event_type="limit",
            tool_name="SafetyController",
            message=f"Workflow limit reached before '{step_name}'.",
            status="warning",
        )
        self.controller.finish_run(AgentStatus.LIMIT_REACHED)
        return metrics

    def _stopped(self, metrics: RunMetrics, run_id: str, where: str) -> RunMetrics:
        """Finalize a run as STOPPED (result discarded, no further actions)."""
        self._log_agent_action(
            run_id=run_id,
            event_type="stop",
            tool_name="StopToken",
            message=f"Workflow halted by user {where}.",
            status="cancelled",
        )
        self.controller.finish_run(AgentStatus.STOPPED)
        return metrics

    # =========================================================================
    # WORKFLOW 1: DISCOVERY WORKFLOW
    # =========================================================================
    def run_discovery_workflow(
        self,
        topic: str,
        categories: Optional[List[str]] = None,
        max_papers: int = 5,
        session: Optional[Any] = None,
    ) -> RunMetrics:
        """Execute bounded Literature Watch discovery workflow."""
        bounded_max = self.controller.clamp_max_papers(max_papers)
        try:
            metrics = self.controller.start_run("Literature Discovery")
        except ControllerStoppedError:
            return self._rejected_metrics("Literature Discovery")
        run_id = metrics.run_id

        self._log_agent_action(
            run_id=run_id,
            event_type="workflow_start",
            tool_name="ScholarOrchestrator",
            message=f"Started Literature Discovery workflow for topic '{topic}' (Max: {bounded_max}).",
            status="info",
            input_summary=f"Topic: {topic}, Categories: {categories}, Max: {bounded_max}",
        )

        try:
            if self.controller.check_cancellation("Pre-search arXiv check"):
                return self._stopped(metrics, run_id, "prior to search")

            # Step 1: Query arXiv
            if not self.controller.consume_step("search_arxiv"):
                return self._limit_reached(metrics, run_id, "search_arxiv")
            self.controller.authorize_tool("search_arxiv")
            if self.controller.check_cancellation("Pre-search arXiv invocation"):
                return self._stopped(metrics, run_id, "before search")

            metrics.current_step = f"Searching arXiv for '{topic}'"
            t0 = time.time()
            search_result = search_arxiv(
                query=topic,
                categories=categories,
                max_results=bounded_max,
                session=session,
            )
            search_duration = int((time.time() - t0) * 1000)

            if self.controller.check_cancellation("Post-search arXiv check"):
                return self._stopped(metrics, run_id, "after search (result discarded)")

            if search_result.error_message:
                metrics.errors_encountered.append(search_result.error_message)
                self._log_agent_action(
                    run_id=run_id,
                    event_type="search",
                    tool_name="ArxivSearchTool",
                    message=f"ArXiv search encountered error: {search_result.error_message}",
                    status="error",
                    duration_ms=search_duration,
                )
                self.controller.finish_run(AgentStatus.FAILED, search_result.error_message)
                return metrics

            metrics.papers_fetched = search_result.total_results_returned
            self._log_agent_action(
                run_id=run_id,
                event_type="search",
                tool_name="ArxivSearchTool",
                message=f"Fetched {metrics.papers_fetched} candidate papers from arXiv.",
                status="success",
                output_summary=f"Found {len(search_result.papers)} papers",
                duration_ms=search_duration,
            )

            # Step 2: Iterate over fetched papers with deduplication & cancellation checks
            for idx, paper in enumerate(search_result.papers, start=1):
                if self.controller.check_cancellation(f"Processing paper {idx}/{len(search_result.papers)}"):
                    return self._stopped(metrics, run_id, f"during paper {idx} processing")

                metrics.current_step = f"Evaluating paper {idx}/{len(search_result.papers)}: '{paper.title[:35]}...'"

                # Run deduplication check
                if not self.controller.consume_step("check_paper_duplicate"):
                    return self._limit_reached(metrics, run_id, "check_paper_duplicate")
                self.controller.authorize_tool("check_paper_duplicate")
                if self.controller.check_cancellation("Pre-dedup invocation"):
                    return self._stopped(metrics, run_id, "before deduplication")

                t_dedup = time.time()
                dedup_res = check_paper_duplicate(
                    title=paper.title,
                    arxiv_id=paper.arxiv_id,
                    db_path=self.db_path,
                )
                dedup_duration = int((time.time() - t_dedup) * 1000)

                if self.controller.check_cancellation("Post-dedup check"):
                    return self._stopped(metrics, run_id, "after deduplication (result discarded)")

                if dedup_res.decision == DedupDecisionType.DUPLICATE:
                    metrics.duplicates_skipped += 1
                    self._log_agent_action(
                        run_id=run_id,
                        event_type="deduplicate",
                        tool_name="DeduplicationTool",
                        message=f"Skipped duplicate paper: '{paper.title[:40]}...'. Reason: {dedup_res.reason}",
                        status="warning",
                        input_summary=paper.arxiv_id,
                        duration_ms=dedup_duration,
                    )
                    continue

                if dedup_res.decision == DedupDecisionType.UNCERTAIN:
                    metrics.uncertain_flagged += 1
                    self._log_agent_action(
                        run_id=run_id,
                        event_type="deduplicate",
                        tool_name="DeduplicationTool",
                        message=f"Flagged uncertain duplicate for manual review: '{paper.title[:40]}...'. Reason: {dedup_res.reason}",
                        status="warning",
                        input_summary=paper.arxiv_id,
                        duration_ms=dedup_duration,
                    )

                # Step 3: Ingest verified new or reviewable paper into SQLite
                if not self.controller.consume_step("insert_paper"):
                    return self._limit_reached(metrics, run_id, "insert_paper")
                self.controller.authorize_tool("insert_paper")
                if self.controller.check_cancellation("Pre-insert invocation"):
                    return self._stopped(metrics, run_id, "before insert")

                if not self.controller.reserve_paper_slot():
                    return self._limit_reached(metrics, run_id, "insert_paper (session paper cap)")

                if self.controller.check_cancellation("Post-reservation check"):
                    self.controller.release_paper_slot()
                    return self._stopped(metrics, run_id, "before insert (reservation released)")

                try:
                    saved_id = repo.insert_paper(
                        title=paper.title,
                        authors=paper.authors,
                        abstract=paper.abstract,
                        arxiv_id=paper.arxiv_id,
                        published_date=paper.published_date,
                        updated_date=paper.updated_date,
                        categories=paper.categories,
                        paper_url=paper.paper_url,
                        pdf_url=paper.pdf_url,
                        status="unread",
                        db_path=self.db_path,
                    )
                except Exception:
                    # Insert failed/raised: release the reservation exactly once.
                    self.controller.release_paper_slot()
                    raise

                if self.controller.check_cancellation("Post-insert check"):
                    # Paper may already be persisted; keep reservation, discard result,
                    # and perform no further actions.
                    return self._stopped(metrics, run_id, "after insert (result discarded)")

                if saved_id:
                    metrics.papers_saved += 1
                    self._log_agent_action(
                        run_id=run_id,
                        event_type="ingest",
                        tool_name="Repository",
                        message=f"Saved new paper #{saved_id}: '{paper.title[:40]}...'",
                        status="success",
                        output_summary=f"Inserted paper ID {saved_id}",
                    )
                else:
                    # No row inserted (e.g., duplicate/integrity): release reservation.
                    self.controller.release_paper_slot()

            # Workflow completed successfully
            metrics.current_step = "Discovery workflow complete"
            self._log_agent_action(
                run_id=run_id,
                event_type="workflow_complete",
                tool_name="ScholarOrchestrator",
                message=f"Discovery completed. Fetched: {metrics.papers_fetched}, Saved: {metrics.papers_saved}, Duplicates: {metrics.duplicates_skipped}.",
                status="success",
            )
            self.controller.finish_run(AgentStatus.COMPLETED)
            return metrics

        except (ToolDeniedError, ControllerStoppedError) as exc:
            err_msg = f"Discovery workflow blocked by safety controller: {type(exc).__name__}"
            metrics.errors_encountered.append(err_msg)
            self._log_agent_action(run_id, "error", "ScholarOrchestrator", err_msg, "error")
            self.controller.finish_run(AgentStatus.FAILED, err_msg)
            return metrics
        except Exception as exc:
            err_msg = f"Unexpected error in discovery workflow: {str(exc)}"
            metrics.errors_encountered.append(err_msg)
            self._log_agent_action(run_id, "error", "ScholarOrchestrator", err_msg, "error")
            self.controller.finish_run(AgentStatus.FAILED, err_msg)
            return metrics

    # =========================================================================
    # WORKFLOW 2: ANALYSIS WORKFLOW
    # =========================================================================
    def run_analysis_workflow(
        self,
        paper_id: Optional[int] = None,
        max_papers: int = 5,
        client: Optional[Any] = None,
    ) -> RunMetrics:
        """Execute AI Paper Analysis workflow."""
        bounded_max = self.controller.clamp_max_papers(max_papers)
        try:
            metrics = self.controller.start_run("Paper Analysis")
        except ControllerStoppedError:
            return self._rejected_metrics("Paper Analysis")
        run_id = metrics.run_id

        self._log_agent_action(
            run_id=run_id,
            event_type="workflow_start",
            tool_name="ScholarOrchestrator",
            message=f"Started Paper Analysis workflow (Target ID: {paper_id or 'Batch unanalyzed'}, Max: {bounded_max}).",
            status="info",
        )

        try:
            # 1. Retrieve target papers
            target_papers: List[Dict[str, Any]] = []
            if paper_id is not None:
                p = repo.get_paper_by_id(paper_id, db_path=self.db_path)
                if p:
                    target_papers.append(p)
                else:
                    err_msg = f"Paper ID {paper_id} not found in database."
                    self._log_agent_action(run_id, "error", "Repository", err_msg, "error")
                    self.controller.finish_run(AgentStatus.FAILED, err_msg)
                    return metrics
            else:
                unread_papers = repo.list_papers(status="unread", limit=bounded_max, db_path=self.db_path)
                reading_papers = repo.list_papers(status="reading", limit=bounded_max, db_path=self.db_path)
                candidates = unread_papers + reading_papers
                for cand in candidates:
                    if len(target_papers) >= bounded_max:
                        break
                    existing_analysis = repo.get_analysis_by_paper_id(cand["id"], db_path=self.db_path)
                    if not existing_analysis:
                        target_papers.append(cand)

            if not target_papers:
                metrics.current_step = "No unanalyzed papers found"
                self._log_agent_action(
                    run_id=run_id,
                    event_type="workflow_complete",
                    tool_name="ScholarOrchestrator",
                    message="No eligible unanalyzed papers found in library.",
                    status="info",
                )
                self.controller.finish_run(AgentStatus.COMPLETED)
                return metrics

            # 2. Process each paper with isolation & cancellation checks
            for idx, paper in enumerate(target_papers, start=1):
                if self.controller.check_cancellation(f"Analyzing paper {idx}/{len(target_papers)}"):
                    return self._stopped(metrics, run_id, f"before analyzing paper #{paper['id']}")

                metrics.current_step = f"Analyzing paper {idx}/{len(target_papers)}: '{paper['title'][:35]}...'"

                try:
                    # Step 2a: Sanitize the COMPLETE untrusted payload (metadata + abstract)
                    if not self.controller.consume_step("sanitize_paper_content"):
                        return self._limit_reached(metrics, run_id, "sanitize_paper_content")
                    self.controller.authorize_tool("sanitize_paper_content")
                    if self.controller.check_cancellation("Pre-sanitize invocation"):
                        return self._stopped(metrics, run_id, "before sanitization")

                    t_san = time.time()
                    untrusted_payload = (
                        f"Title: {paper.get('title', '')}\n"
                        f"Authors: {paper.get('authors') or ''}\n"
                        f"Categories: {paper.get('categories') or ''}\n"
                        f"Abstract:\n{paper.get('abstract', '')}"
                    )
                    san_report = sanitize_paper_content(untrusted_payload)
                    san_duration = int((time.time() - t_san) * 1000)

                    if self.controller.check_cancellation("Post-sanitize check"):
                        return self._stopped(metrics, run_id, "after sanitization (result discarded)")

                    if not san_report.is_safe:
                        threat_summary = "; ".join(san_report.threats_detected)
                        repo.update_paper_status(paper["id"], "quarantined", db_path=self.db_path)
                        self._log_agent_action(
                            run_id=run_id,
                            event_type="sanitize",
                            tool_name="SanitizerTool",
                            message=f"Unsafe content detected in paper #{paper['id']}: {threat_summary}. Paper quarantined; analysis skipped.",
                            status="warning",
                            duration_ms=san_duration,
                        )
                        continue

                    # Step 2b: Invoke Gemini Analysis Tool
                    if not self.controller.consume_step("analyze_paper_text"):
                        return self._limit_reached(metrics, run_id, "analyze_paper_text")
                    self.controller.authorize_tool("analyze_paper_text")
                    if self.controller.check_cancellation("Pre-analysis invocation"):
                        return self._stopped(metrics, run_id, "before analysis")

                    t_llm = time.time()
                    analysis_res = analyze_paper_text(
                        title=paper["title"],
                        abstract=paper.get("abstract", ""),
                        authors=paper.get("authors"),
                        categories=paper.get("categories"),
                        client=client,
                    )
                    llm_duration = int((time.time() - t_llm) * 1000)

                    if self.controller.check_cancellation("Post-analysis check"):
                        return self._stopped(metrics, run_id, "after analysis (result discarded)")

                    # Step 2c: Save structured analysis to SQLite
                    if not self.controller.consume_step("insert_analysis"):
                        return self._limit_reached(metrics, run_id, "insert_analysis")
                    self.controller.authorize_tool("insert_analysis")
                    if self.controller.check_cancellation("Pre-insert-analysis invocation"):
                        return self._stopped(metrics, run_id, "before analysis insert")

                    analysis_id = repo.insert_analysis(
                        paper_id=paper["id"],
                        summary=analysis_res.summary,
                        research_problem=analysis_res.research_problem,
                        methodology=analysis_res.methodology,
                        key_findings=analysis_res.key_findings,
                        limitations=analysis_res.limitations,
                        contributions=analysis_res.contributions,
                        relevance_explanation=analysis_res.relevance_explanation,
                        model_name=analysis_res.model_name,
                        db_path=self.db_path,
                    )

                    if self.controller.check_cancellation("Post-insert-analysis check"):
                        return self._stopped(metrics, run_id, "after analysis insert (result discarded)")

                    metrics.analyses_completed += 1
                    self._log_agent_action(
                        run_id=run_id,
                        event_type="analysis",
                        tool_name="PaperAnalysisTool",
                        message=f"Analysis completed and saved for paper #{paper['id']} (Analysis #{analysis_id}).",
                        status="success",
                        duration_ms=llm_duration,
                    )

                except (ToolDeniedError, ControllerStoppedError):
                    raise
                except Exception as paper_err:
                    err_text = f"Failed to analyze paper #{paper['id']} ('{paper.get('title', 'Untitled')}'): {str(paper_err)}"
                    metrics.errors_encountered.append(err_text)
                    self._log_agent_action(
                        run_id=run_id,
                        event_type="error",
                        tool_name="PaperAnalysisTool",
                        message=err_text,
                        status="error",
                    )
                    continue

            metrics.current_step = "Analysis workflow complete"
            self._log_agent_action(
                run_id=run_id,
                event_type="workflow_complete",
                tool_name="ScholarOrchestrator",
                message=f"Analysis workflow finished. Completed: {metrics.analyses_completed}/{len(target_papers)} papers.",
                status="success" if metrics.analyses_completed > 0 else "warning",
            )
            self.controller.finish_run(AgentStatus.COMPLETED)
            return metrics

        except (ToolDeniedError, ControllerStoppedError) as exc:
            err_msg = f"Analysis workflow blocked by safety controller: {type(exc).__name__}"
            metrics.errors_encountered.append(err_msg)
            self._log_agent_action(run_id, "error", "ScholarOrchestrator", err_msg, "error")
            self.controller.finish_run(AgentStatus.FAILED, err_msg)
            return metrics
        except Exception as exc:
            err_msg = f"Unexpected failure in analysis workflow: {str(exc)}"
            metrics.errors_encountered.append(err_msg)
            self._log_agent_action(run_id, "error", "ScholarOrchestrator", err_msg, "error")
            self.controller.finish_run(AgentStatus.FAILED, err_msg)
            return metrics

    # =========================================================================
    # WORKFLOW 3: WEEKLY BRIEF WORKFLOW
    # =========================================================================
    def run_weekly_brief_workflow(
        self,
        week_start: Optional[str] = None,
        week_end: Optional[str] = None,
    ) -> RunMetrics:
        """Execute autonomous Weekly Brief generation workflow."""
        try:
            metrics = self.controller.start_run("Weekly Brief Synthesis")
        except ControllerStoppedError:
            return self._rejected_metrics("Weekly Brief Synthesis")
        run_id = metrics.run_id

        self._log_agent_action(
            run_id=run_id,
            event_type="workflow_start",
            tool_name="ScholarOrchestrator",
            message="Started Weekly Research Brief synthesis workflow.",
            status="info",
        )

        try:
            if self.controller.check_cancellation("Pre-brief generation check"):
                return self._stopped(metrics, run_id, "prior to brief generation")

            if not self.controller.consume_step("generate_weekly_brief"):
                return self._limit_reached(metrics, run_id, "generate_weekly_brief")
            self.controller.authorize_tool("generate_weekly_brief")
            if self.controller.check_cancellation("Pre-brief invocation"):
                return self._stopped(metrics, run_id, "before brief generation")

            metrics.current_step = "Synthesizing research intelligence digest"
            t0 = time.time()
            brief_result = generate_weekly_brief(
                week_start=week_start,
                week_end=week_end,
                persist=True,
                db_path=self.db_path,
            )
            duration = int((time.time() - t0) * 1000)

            if self.controller.check_cancellation("Post-brief check"):
                return self._stopped(metrics, run_id, "after brief generation (result discarded)")

            if not brief_result.is_sufficient_data:
                self._log_agent_action(
                    run_id=run_id,
                    event_type="brief",
                    tool_name="WeeklyBriefTool",
                    message="Insufficient data to synthesize research brief.",
                    status="warning",
                    duration_ms=duration,
                )
            else:
                self._log_agent_action(
                    run_id=run_id,
                    event_type="brief",
                    tool_name="WeeklyBriefTool",
                    message=f"Weekly brief #{brief_result.brief_id} generated successfully ({brief_result.papers_analyzed} papers synthesized).",
                    status="success",
                    duration_ms=duration,
                )

            metrics.current_step = "Brief workflow complete"
            self.controller.finish_run(AgentStatus.COMPLETED)
            return metrics

        except (ToolDeniedError, ControllerStoppedError) as exc:
            err_msg = f"Brief workflow blocked by safety controller: {type(exc).__name__}"
            metrics.errors_encountered.append(err_msg)
            self._log_agent_action(run_id, "error", "ScholarOrchestrator", err_msg, "error")
            self.controller.finish_run(AgentStatus.FAILED, err_msg)
            return metrics
        except Exception as exc:
            err_msg = f"Unexpected failure in brief workflow: {str(exc)}"
            metrics.errors_encountered.append(err_msg)
            self._log_agent_action(run_id, "error", "WeeklyBriefTool", err_msg, "error")
            self.controller.finish_run(AgentStatus.FAILED, err_msg)
            return metrics