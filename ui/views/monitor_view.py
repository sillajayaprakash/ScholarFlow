"""Agent Monitor View for ScholarFlow (Track 3 Core Observability Hub).

Features:
- Live Agent Lifecycle Status (IDLE, RUNNING, COMPLETED, STOPPED, FAILED)
- Prominent Emergency STOP Kill Switch Button
- Active Pipeline Visualizer (Query -> Deduplicate -> Sanitize -> LLM Analysis -> Commit)
- Safety Guardrail & Quota Monitor (Max papers, Rate limits, Timeout limits)
- Real-time Execution Logs from `agent_logs` SQLite table with filtering
- Run History Audit Trail with latency and paper counts
- Prompt Injection Defense & Safety Boundary Verification
"""

import streamlit as st
import pandas as pd
import db.repository as repo
from agent.controller import AgentStatus, SafetyController
from ui.components.cards import render_page_header, render_metric_card, get_status_badge


def render_monitor_view(controller: SafetyController):
    """Render the Track 3 Agent Monitor console."""
    render_page_header(
        title="Agent Monitor & Safety Controller",
        subtitle="Complete Observability, Bounded Autonomy Guardrails, and Emergency Kill Switch",
        badge_text="Track 3: Observability",
    )

    metrics = controller.get_current_metrics()
    current_status = metrics.status if metrics else AgentStatus.IDLE

    # 1. Top Safety & Kill Switch Banner
    banner_border = "#10B981" if current_status == AgentStatus.RUNNING else "#1F293D"
    if current_status in (AgentStatus.STOPPED, AgentStatus.FAILED):
        banner_border = "#EF4444"

    with st.container():
        st.markdown(
            f"""
            <div class="sf-card" style="border-color: {banner_border}; padding: 1.2rem;">
                <div style="display: flex; justify-content: space-between; align-items: center;">
                    <div>
                        <span style="font-size: 0.8rem; color: #94A3B8; font-weight: 600;">ACTIVE AGENT STATE:</span>
                        <span style="margin-left: 0.5rem;">{get_status_badge(current_status.value)}</span>
                        <div style="font-size: 0.95rem; color: #F8FAFC; margin-top: 0.4rem; font-weight: 600;">
                            {metrics.current_step if metrics else 'System IDLE — Ready for workflow execution'}
                        </div>
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        col_stop, col_reset = st.columns([1.5, 1.0])
        with col_stop:
            is_running = current_status == AgentStatus.RUNNING
            if st.button("🛑 EMERGENCY KILL SWITCH (STOP)", disabled=not is_running, type="secondary", use_container_width=True):
                controller.emergency_stop("Emergency STOP button triggered from Agent Monitor")
                st.warning("Emergency STOP triggered. Active steps halted safely.")
                st.rerun()
        with col_reset:
            if st.button("🔄 Refresh Telemetry", use_container_width=True):
                st.rerun()

    st.markdown("<div style='margin-top: 1rem;'></div>", unsafe_allow_html=True)

    # 2. Safety Limits & Pipeline Step Visualizer
    st.subheader("🛡️ Safety Guardrails & Step Visualizer")
    g1, g2, g3, g4 = st.columns(4)
    with g1:
        render_metric_card("Batch Ceiling", f"{controller.ABSOLUTE_MAX_PAPERS} Papers", "Bounded limit")
    with g2:
        render_metric_card("Default Batch", f"{controller.DEFAULT_MAX_PAPERS} Papers", "Standard pace")
    with g3:
        render_metric_card("Step Timeout", f"{int(controller.STEP_TIMEOUT_SECONDS)}s", "Max I/O duration")
    with g4:
        render_metric_card("arXiv Rate Delay", "3.0s", "Anti-abuse rate limit")

    st.markdown(
        """
        <div class="sf-card" style="margin-top: 1rem; padding: 1rem;">
            <div style="font-size: 0.8rem; color: #94A3B8; font-weight: 600; margin-bottom: 0.6rem;">
                PIPELINE EXECUTION FLOW:
            </div>
            <div style="display: flex; gap: 0.5rem; flex-wrap: wrap; align-items: center; font-size: 0.8rem;">
                <span class="sf-badge sf-badge-indigo">1. ArXiv Query</span> ➡️
                <span class="sf-badge sf-badge-indigo">2. Deduplication</span> ➡️
                <span class="sf-badge sf-badge-indigo">3. Content Sanitization</span> ➡️
                <span class="sf-badge sf-badge-indigo">4. Gemini Analysis</span> ➡️
                <span class="sf-badge sf-badge-teal">5. SQLite Commit</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.markdown("<div style='margin-top: 1rem;'></div>", unsafe_allow_html=True)

    # 3. Real-Time Tool Execution Logs
    st.subheader("📜 Live Tool Execution Audit Logs")
    filter_col, _ = st.columns([1, 2])
    with filter_col:
        log_status_filter = st.selectbox("Log Status Filter", options=["All", "success", "warning", "error", "cancelled"], index=0)

    filter_arg = None if log_status_filter == "All" else log_status_filter
    db_logs = repo.list_agent_logs(status=filter_arg, limit=50)

    if not db_logs:
        st.info("No logs match the selected filter.")
    else:
        df_logs = pd.DataFrame(db_logs)[["id", "created_at", "run_id", "tool_name", "event_type", "status", "message", "duration_ms"]]
        df_logs.rename(columns={
            "created_at": "Timestamp",
            "run_id": "Run ID",
            "tool_name": "Tool",
            "event_type": "Event",
            "status": "Status",
            "message": "Details",
            "duration_ms": "Latency (ms)",
        }, inplace=True)
        st.dataframe(df_logs, use_container_width=True, hide_index=True)

    # 4. Run History
    st.markdown("<div style='margin-top: 1.5rem;'></div>", unsafe_allow_html=True)
    st.subheader("📊 Session Run History")
    history = controller.get_run_history()
    if not history:
        st.caption("No workflow runs completed in this session yet.")
    else:
        hist_records = []
        for h in reversed(history[-10:]):
            hist_records.append({
                "Run ID": h.run_id,
                "Workflow": h.workflow_type,
                "Status": h.status.value,
                "Duration (s)": h.duration_seconds,
                "Fetched": h.papers_fetched,
                "Saved": h.papers_saved,
                "Duplicates": h.duplicates_skipped,
                "Analyses": h.analyses_completed,
                "Errors": len(h.errors_encountered),
            })
        st.dataframe(pd.DataFrame(hist_records), use_container_width=True, hide_index=True)
