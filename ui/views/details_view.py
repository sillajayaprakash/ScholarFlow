"""Paper Details & AI Analysis Deep-Dive View for ScholarFlow.

Features:
- Full paper metadata and abstract presentation
- Structural prompt-injection safe verification badge
- AI Analysis tabbed breakdown (Summary, Problem, Methodology, Key Findings, Limitations, Contributions, Relevance)
- On-demand trigger for Gemini analysis if not yet analyzed
- Personal study notes editor saved to SQLite
"""

import os
import html
import streamlit as st
from datetime import datetime
import db.repository as repo
from agent.controller import SafetyController
from agent.orchestrator import ScholarOrchestrator
from tools.sanitizer_tool import sanitize_paper_content
from ui.components.cards import render_page_header, render_empty_state, get_status_badge


def _esc(value) -> str:
    """HTML-escape untrusted paper content so it is never rendered as markup."""
    return html.escape("" if value is None else str(value))


def render_details_view(orchestrator: ScholarOrchestrator, controller: SafetyController):
    """Render the deep comprehension analysis viewer for a selected paper."""
    render_page_header(
        title="Paper Comprehension Deep-Dive",
        subtitle="Standardized Academic Breakdown, Structural Sanitization, and Study Notes",
        badge_text="AI Analysis",
    )

    all_papers = repo.list_papers(limit=200)
    if not all_papers:
        render_empty_state(
            icon="📄",
            title="No Papers in Library",
            description="Ingest papers via Literature Watch to view structured AI analyses.",
            action_text="Literature Watch is ready",
        )
        return

    # Paper Selector Dropdown
    paper_options = {p["id"]: f"{p['title']} ({p.get('arxiv_id') or 'ID: ' + str(p['id'])})" for p in all_papers}
    default_id = st.session_state.get("selected_paper_id", all_papers[0]["id"])
    if default_id not in paper_options:
        default_id = all_papers[0]["id"]

    selected_id = st.selectbox(
        "Select Paper to Inspect",
        options=list(paper_options.keys()),
        format_func=lambda x: paper_options[x],
        index=list(paper_options.keys()).index(default_id),
        key="details_paper_selector",
    )
    st.session_state.selected_paper_id = selected_id

    paper = repo.get_paper_by_id(selected_id)
    if not paper:
        st.error("Selected paper could not be found.")
        return

    # Header Card
    with st.container():
        st.markdown(
            f"""
            <div class="sf-card">
                <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 0.5rem;">
                    <h3 style="color: #F8FAFC; margin: 0; font-size: 1.25rem;">{_esc(paper['title'])}</h3>
                    <div>{get_status_badge(paper.get('status', 'unread'))}</div>
                </div>
                <div style="font-size: 0.85rem; color: #94A3B8; margin-bottom: 0.6rem;">
                    <strong>Authors:</strong> {_esc(paper.get('authors', 'Unknown'))} &nbsp;|&nbsp; 
                    <strong>Published:</strong> {_esc(paper.get('published_date', 'Unknown')[:10] if paper.get('published_date') else 'N/A')} &nbsp;|&nbsp; 
                    <strong>Categories:</strong> {_esc(paper.get('categories') or 'cs.AI')}
                </div>
                <div style="font-size: 0.85rem; color: #E2E8F0; line-height: 1.5; margin-bottom: 0.8rem;">
                    <strong>Abstract:</strong><br/>
                    {_esc(paper.get('abstract', ''))}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # External Links Row
        l1, l2, l3 = st.columns([1, 1, 2])
        with l1:
            if paper.get("pdf_url"):
                st.link_button("📥 Open Official PDF", paper["pdf_url"], use_container_width=True)
        with l2:
            if paper.get("paper_url"):
                st.link_button("🌐 arXiv Abstract Page", paper["paper_url"], use_container_width=True)

    st.markdown("<div style='margin-top: 1rem;'></div>", unsafe_allow_html=True)

    # Prompt Injection Security Scan Badge
    san_report = sanitize_paper_content(paper.get("abstract", ""))
    if san_report.is_safe:
        st.markdown(
            """
            <div style="background-color: rgba(20, 184, 166, 0.1); border: 1px solid rgba(20, 184, 166, 0.3); border-radius: 6px; padding: 0.6rem 0.9rem; margin-bottom: 1.2rem; font-size: 0.82rem; color: #14B8A6;">
                🛡️ <strong>Safety Verified:</strong> Content passed heuristic safety checks and is enclosed within structural <code>&lt;paper_content&gt;</code> isolation boundaries.
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f"""
            <div style="background-color: rgba(239, 68, 68, 0.1); border: 1px solid rgba(239, 68, 68, 0.3); border-radius: 6px; padding: 0.6rem 0.9rem; margin-bottom: 1.2rem; font-size: 0.82rem; color: #F87171;">
                ⚠️ <strong>Suspicious Instructions Flagged:</strong> {_esc('; '.join(san_report.threats_detected))}. Untrusted tags have been neutralized.
            </div>
            """,
            unsafe_allow_html=True,
        )

    # AI Analysis Retrieval / Trigger
    analysis = repo.get_analysis_by_paper_id(paper["id"])

    if not analysis:
        st.info("This paper has not been analyzed yet. Run an autonomous AI analysis breakdown below.")
        
        # Check API key configuration status
        api_key = os.getenv("GEMINI_API_KEY", "")
        is_configured = bool(api_key and api_key != "your_gemini_api_key_here")
        
        if not is_configured:
            st.warning("⚠️ GEMINI_API_KEY is not configured in your .env file. Please add your key to enable live AI analysis.")

        if st.button("🤖 Generate AI Paper Analysis", type="primary", disabled=not is_configured or controller.is_busy()):
            with st.spinner("Invoking Gemini analysis workflow..."):
                metrics = orchestrator.run_analysis_workflow(paper_id=paper["id"])
                if metrics.analyses_completed > 0:
                    st.success("Analysis generated and saved!")
                    st.rerun()
                else:
                    st.error(f"Analysis failed: {'; '.join(metrics.errors_encountered)}")
    else:
        # Display 5 Structured Analysis Tabs
        st.markdown(
            f"""
            <div style="font-size: 0.85rem; color: #94A3B8; margin-bottom: 0.5rem;">
                Model: <code>{analysis.get('model_name', 'gemini-2.5-flash')}</code> &nbsp;|&nbsp; Generated: <code>{analysis.get('created_at', '')[:19]}</code>
            </div>
            """,
            unsafe_allow_html=True,
        )

        t_sum, t_prob, t_meth, t_find, t_lim = st.tabs([
            "📋 Executive Summary",
            "🎯 Problem & Contributions",
            "⚙️ Methodology",
            "📊 Key Findings",
            "⚠️ Limitations & Relevance",
        ])

        with t_sum:
            st.markdown(f"**Executive Summary:**\n\n{analysis.get('summary', 'N/A')}")
        with t_prob:
            st.markdown(f"**Research Problem:**\n\n{analysis.get('research_problem', 'N/A')}")
            st.markdown(f"\n**Core Contributions:**\n\n{analysis.get('contributions', 'N/A')}")
        with t_meth:
            st.markdown(f"**Methodology & Architecture:**\n\n{analysis.get('methodology', 'N/A')}")
        with t_find:
            st.markdown(f"**Key Findings & Empirical Results:**\n\n{analysis.get('key_findings', 'N/A')}")
        with t_lim:
            st.markdown(f"**Limitations & Critiques:**\n\n{analysis.get('limitations', 'N/A')}")
            st.markdown(f"\n**Relevance & Actionable Takeaways:**\n\n{analysis.get('relevance_explanation', 'N/A')}")

    # Personal Study Notes Section
    st.markdown("<div style='margin-top: 2rem;'></div>", unsafe_allow_html=True)
    st.subheader("📝 Personal Reading Notes")
    existing_plan = next((p for p in repo.list_reading_plans() if p.get("paper_id") == paper["id"]), None)
    current_notes = existing_plan.get("notes", "") if existing_plan else ""

    notes_text = st.text_area("Study & Comprehension Notes", value=current_notes or "", height=120, key=f"notes_{paper['id']}")
    if st.button("💾 Save Notes", key=f"save_notes_{paper['id']}"):
        if existing_plan:
            repo.update_reading_plan_status(existing_plan["plan_id"], existing_plan["plan_status"], notes=notes_text)
            st.success("Study notes updated.")
        else:
            repo.create_reading_plan(
                paper_id=paper["id"],
                scheduled_date=datetime.now().date().isoformat(),
                priority="medium",
                notes=notes_text,
            )
            st.success("Notes saved and paper added to Reading Planner!")
        st.rerun()
