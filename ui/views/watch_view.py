"""Literature Watch View for ScholarFlow.

Provides:
- Search topic query builder with arXiv category filters
- Bounded batch slider (1 to 10 max)
- Autonomous discovery runner with real-time feedback
- Display of newly fetched results and duplicate audit stats
"""

import streamlit as st
import db.repository as repo
from agent.controller import AgentStatus, SafetyController
from agent.orchestrator import ScholarOrchestrator
from ui.components.cards import render_page_header, render_empty_state, get_status_badge


def render_watch_view(orchestrator: ScholarOrchestrator, controller: SafetyController):
    """Render the Literature Watch discovery interface."""
    render_page_header(
        title="Literature Watch",
        subtitle="Automated & Bounded Pre-print Discovery via official arXiv Atom API",
        badge_text="Discovery Engine",
    )

    # 1. Configuration Panel
    with st.container():
        st.markdown(
            """
            <div class="sf-card">
                <div style="font-weight: 600; font-size: 0.95rem; color: #F8FAFC; margin-bottom: 0.8rem;">
                    Configure Discovery Sweep
                </div>
            """,
            unsafe_allow_html=True,
        )

        c1, c2 = st.columns([1.5, 1.0])
        with c1:
            topic_query = st.text_input(
                "Research Query Keywords",
                value="Reasoning in Large Language Models",
                placeholder="e.g. Multi-agent debate, Graph Neural Networks",
                key="watch_query_input",
            )
        with c2:
            categories = st.multiselect(
                "arXiv Primary Categories",
                options=["cs.AI", "cs.CL", "cs.CV", "cs.LG", "stat.ML", "cs.RO", "cs.SE"],
                default=["cs.AI", "cs.CL"],
                key="watch_cat_select",
            )

        s1, s2 = st.columns([1.5, 1.0])
        with s1:
            batch_size = st.slider(
                "Bounded Paper Limit (Max 10)",
                min_value=1,
                max_value=10,
                value=5,
                help="Hard safety limit enforcing bounded agent autonomy.",
                key="watch_slider",
            )
        with s2:
            st.markdown("<div style='margin-top: 1.8rem;'></div>", unsafe_allow_html=True)
            is_busy = controller.is_busy()
            run_btn = st.button("🚀 Run Discovery Sweep", disabled=is_busy, type="primary", use_container_width=True)

        st.markdown("</div>", unsafe_allow_html=True)

    # 2. Execution Trigger
    if run_btn:
        with st.spinner(f"Agent querying arXiv for '{topic_query}'..."):
            metrics = orchestrator.run_discovery_workflow(
                topic=topic_query,
                categories=categories,
                max_papers=batch_size,
            )

            if metrics.status == AgentStatus.COMPLETED:
                st.success(
                    f"✅ Sweep complete! Fetched {metrics.papers_fetched} candidates. "
                    f"Saved {metrics.papers_saved} new papers. Skipped {metrics.duplicates_skipped} duplicates."
                )
            elif metrics.status == AgentStatus.STOPPED:
                st.warning("⚠️ Workflow halted by user emergency STOP.")
            else:
                st.error(f"❌ Workflow failed: {'; '.join(metrics.errors_encountered)}")

    # 3. Discovery Audit Feed
    st.subheader("📚 Discovered Pre-prints in Library")
    discovered_papers = repo.list_papers(status="unread", limit=20)
    
    if not discovered_papers:
        render_empty_state(
            icon="🔭",
            title="No Unread Discovered Papers",
            description="Configure a search above and click 'Run Discovery Sweep' to monitor and ingest new pre-prints.",
            action_text="Literature Watch is ready",
        )
    else:
        for paper in discovered_papers:
            with st.container():
                st.markdown(
                    f"""
                    <div class="sf-card">
                        <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 0.3rem;">
                            <div style="font-size: 1rem; font-weight: 700; color: #F8FAFC;">
                                {paper['title']}
                            </div>
                            <div>
                                <span class="sf-badge sf-badge-muted" style="margin-right: 0.4rem;">{paper.get('categories') or 'arXiv'}</span>
                                {get_status_badge(paper.get('status', 'unread'))}
                            </div>
                        </div>
                        <div style="font-size: 0.8rem; color: #94A3B8; margin-bottom: 0.5rem;">
                            ✍️ {paper.get('authors', 'Unknown Authors')} | 🆔 <span class="sf-mono">{paper.get('arxiv_id') or 'N/A'}</span> | 📅 {paper.get('published_date', '')[:10]}
                        </div>
                        <div style="font-size: 0.82rem; color: #CBD5E1; margin-bottom: 0.8rem;">
                            {paper.get('abstract', '')}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                b1, b2, b3 = st.columns([1, 1, 1])
                with b1:
                    if st.button("📄 Deep Analyze", key=f"watch_an_{paper['id']}", type="primary", use_container_width=True):
                        st.session_state.selected_paper_id = paper["id"]
                        st.session_state.current_screen = "📄 Paper Details"
                        st.rerun()
                with b2:
                    if st.button("📅 Add to Reading Plan", key=f"watch_plan_{paper['id']}", use_container_width=True):
                        st.session_state.selected_paper_id = paper["id"]
                        st.session_state.current_screen = "📅 Reading Planner"
                        st.rerun()
                with b3:
                    if paper.get("pdf_url"):
                        st.link_button("📥 Direct PDF", paper["pdf_url"], use_container_width=True)
