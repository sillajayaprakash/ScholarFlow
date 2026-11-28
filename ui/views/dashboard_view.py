"""Dashboard View for ScholarFlow.

Displays:
- Real-time library metrics (Total papers, Analyzed papers, Reading tasks, Saved briefs)
- Quick-run autonomous discovery workflow trigger
- Recent paper discoveries with one-click navigation
- Reading milestone progress snapshot
- Recent agent audit trail
"""

import streamlit as st
import db.repository as repo
from agent.controller import AgentStatus, SafetyController
from agent.orchestrator import ScholarOrchestrator
from ui.components.cards import render_page_header, render_metric_card, render_empty_state, get_status_badge


def render_dashboard_view(orchestrator: ScholarOrchestrator, controller: SafetyController):
    """Render the primary research dashboard."""
    render_page_header(
        title="Research Mission Control",
        subtitle="Autonomous Literature Discovery, Comprehension, and Study Planning Overview",
        badge_text="Track 3: Autonomous Agent",
    )

    # 1. Real SQLite Data Aggregation
    all_papers = repo.list_papers(limit=200)
    total_papers = len(all_papers)
    analyzed_papers = len([p for p in all_papers if p.get("status") == "analyzed"])
    reading_plans = repo.list_reading_plans()
    completed_plans = len([p for p in reading_plans if p.get("plan_status") == "completed"])
    briefs = repo.list_weekly_briefs(limit=5)

    # 2. Top Metric Row (4 columns)
    m1, m2, m3, m4 = st.columns(4)
    with m1:
        render_metric_card("Total Papers Tracked", total_papers, f"{len([p for p in all_papers if p.get('is_favorite')])} Bookmarked")
    with m2:
        render_metric_card("Deep AI Analyses", analyzed_papers, f"{(analyzed_papers/total_papers*100):.0f}% Analyzed" if total_papers else "0% Analyzed")
    with m3:
        render_metric_card("Reading Milestones", f"{completed_plans}/{len(reading_plans)}", f"{len(reading_plans) - completed_plans} Pending")
    with m4:
        render_metric_card("Weekly Syntheses", len(briefs), "Evidence-based digests")

    st.markdown("<div style='margin-top: 1.5rem;'></div>", unsafe_allow_html=True)

    # 3. Dual Main Content Panels
    col_left, col_right = st.columns([1.3, 1.0])

    with col_left:
        st.subheader("🔭 Recent Discoveries")
        recent_papers = all_papers[:5]
        if not recent_papers:
            render_empty_state(
                icon="📚",
                title="Your Research Library is Empty",
                description="Trigger an autonomous Literature Watch sweep on the right or navigate to Literature Watch to discover recent pre-prints.",
                action_text="Ready to search arXiv",
            )
        else:
            for paper in recent_papers:
                with st.container():
                    st.markdown(
                        f"""
                        <div class="sf-card">
                            <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 0.3rem;">
                                <div style="font-size: 0.95rem; font-weight: 700; color: #F8FAFC;">
                                    {paper['title']}
                                </div>
                                <div>{get_status_badge(paper.get('status', 'unread'))}</div>
                            </div>
                            <div style="font-size: 0.8rem; color: #94A3B8; margin-bottom: 0.5rem;">
                                ✍️ {paper.get('authors', 'Unknown Authors')} | 📅 {paper.get('published_date', 'Unknown')[:10] if paper.get('published_date') else 'N/A'}
                            </div>
                            <div style="font-size: 0.82rem; color: #CBD5E1; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; margin-bottom: 0.6rem;">
                                {paper.get('abstract', '')}
                            </div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                    c1, c2, c3 = st.columns([1, 1, 1])
                    with c1:
                        if st.button("📄 View Details", key=f"dash_view_{paper['id']}", use_container_width=True):
                            st.session_state.selected_paper_id = paper["id"]
                            st.session_state.current_screen = "📄 Paper Details"
                            st.rerun()
                    with c2:
                        is_fav = bool(paper.get("is_favorite", 0))
                        fav_label = "★ Unstar" if is_fav else "☆ Star"
                        if st.button(fav_label, key=f"dash_fav_{paper['id']}", use_container_width=True):
                            repo.toggle_paper_favorite(paper["id"], not is_fav)
                            st.rerun()
                    with c3:
                        if paper.get("pdf_url"):
                            st.link_button("📥 PDF", paper["pdf_url"], use_container_width=True)

    with col_right:
        # Autonomous Workflow Quick-Trigger
        st.subheader("⚡ Quick Agent Workflow")
        with st.container():
            st.markdown(
                """
                <div class="sf-card">
                    <div style="font-size: 0.85rem; font-weight: 600; color: #CBD5E1; margin-bottom: 0.5rem;">
                        Autonomous Literature Watch
                    </div>
                """,
                unsafe_allow_html=True,
            )
            topic_input = st.text_input("Research Topic", value="Autonomous AI Agents", key="dash_topic_input")
            max_p = st.slider("Paper Batch Limit", min_value=1, max_value=10, value=3, key="dash_batch_slider")

            is_busy = controller.is_busy()
            if st.button("🚀 Run Discovery Sweep", disabled=is_busy, type="primary", use_container_width=True):
                with st.spinner("Agent running discovery workflow..."):
                    metrics = orchestrator.run_discovery_workflow(topic=topic_input, max_papers=max_p)
                    if metrics.status == AgentStatus.COMPLETED:
                        st.success(f"Sweep complete! Saved {metrics.papers_saved} new papers ({metrics.duplicates_skipped} duplicates skipped).")
                    elif metrics.status == AgentStatus.STOPPED:
                        st.warning("Discovery was halted by user stop request.")
                    else:
                        st.error(f"Discovery failed: {'; '.join(metrics.errors_encountered)}")
                    st.rerun()

            st.markdown("</div>", unsafe_allow_html=True)

        # Recent Agent Activity Log
        st.subheader("🛡️ Recent Agent Activity")
        recent_logs = repo.list_agent_logs(limit=4)
        if not recent_logs:
            st.info("No agent activity logs recorded yet. Run a workflow to view execution telemetry.")
        else:
            for log in recent_logs:
                st.markdown(
                    f"""
                    <div style="background-color: #131B2A; border-left: 3px solid #6366F1; padding: 0.6rem 0.8rem; margin-bottom: 0.5rem; border-radius: 0 6px 6px 0;">
                        <div style="display: flex; justify-content: space-between; font-size: 0.75rem; color: #94A3B8;">
                            <span><strong>{log['tool_name']}</strong> ({log['event_type']})</span>
                            <span class="sf-mono">{log['created_at'][11:19] if log.get('created_at') else ''}</span>
                        </div>
                        <div style="font-size: 0.8rem; color: #E2E8F0; margin-top: 0.2rem;">
                            {log['message']}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
