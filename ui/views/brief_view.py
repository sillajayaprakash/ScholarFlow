"""Weekly Research Brief View for ScholarFlow.

Features:
- Archive list of synthesized weekly digests
- Trigger on-demand autonomous weekly brief synthesis
- Formatted Markdown reader
- One-click Markdown file download and clipboard copy
"""

import streamlit as st
import db.repository as repo
from agent.controller import SafetyController
from agent.orchestrator import ScholarOrchestrator
from ui.components.cards import render_page_header, render_empty_state


def render_brief_view(orchestrator: ScholarOrchestrator, controller: SafetyController):
    """Render the Weekly Brief synthesis view."""
    render_page_header(
        title="Weekly Research Brief",
        subtitle="Autonomous Cross-Paper Intelligence Synthesis, Emerging Trends, and Study Snapshots",
        badge_text="Weekly Digest",
    )

    # 1. Action Header Row
    c_btn, c_info = st.columns([1.2, 2.0])
    with c_btn:
        is_busy = controller.is_busy()
        if st.button("✨ Synthesize New Weekly Brief", disabled=is_busy, type="primary", use_container_width=True):
            with st.spinner("Synthesizing weekly research intelligence..."):
                metrics = orchestrator.run_weekly_brief_workflow()
                if metrics.errors_encountered:
                    st.error(f"Failed to generate brief: {'; '.join(metrics.errors_encountered)}")
                else:
                    st.success("Weekly research brief generated and archived!")
                st.rerun()

    with c_info:
        st.markdown(
            """
            <div style="font-size: 0.8rem; color: #94A3B8; padding-top: 0.4rem;">
                Aggregates papers from the past 7 days, cross-references verified methodologies, and extracts grounded trends.
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown("<div style='margin-top: 1rem;'></div>", unsafe_allow_html=True)

    # 2. Retrieve Past Briefs
    briefs = repo.list_weekly_briefs(limit=20)

    if not briefs:
        render_empty_state(
            icon="📰",
            title="No Research Briefs Generated Yet",
            description="Click 'Synthesize New Weekly Brief' above to synthesize your current library literature.",
            action_text="Weekly brief generator ready",
        )
        return

    # 3. Archive Selector
    brief_options = {b["id"]: f"Week: {b['week_start']} to {b['week_end']} ({b.get('papers_analyzed', 0)} papers analyzed)" for b in briefs}
    selected_brief_id = st.selectbox(
        "Select Archived Brief",
        options=list(brief_options.keys()),
        format_func=lambda x: brief_options[x],
        key="brief_select",
    )

    current_brief = repo.get_weekly_brief_by_id(selected_brief_id)
    if not current_brief:
        st.error("Selected brief not found.")
        return

    # 4. Export / Download Toolbar
    st.download_button(
        label="📥 Download Digest (.md)",
        data=current_brief.get("content", ""),
        file_name=f"scholarflow_brief_{current_brief['week_start']}.md",
        mime="text/markdown",
        key="dl_brief_md",
    )

    # 5. Formatted Markdown Canvas
    st.markdown(
        f"""
        <div class="sf-card" style="margin-top: 1rem; padding: 1.8rem; line-height: 1.6;">
        """,
        unsafe_allow_html=True,
    )
    st.markdown(current_brief.get("content", ""))
    st.markdown("</div>", unsafe_allow_html=True)
