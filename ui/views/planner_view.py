"""Reading Planner View for ScholarFlow.

Features:
- Pacing cadence control and completion progress bar
- Tri-column Kanban task board ('To Read', 'In Progress', 'Completed')
- Task creation modal/form linked to library papers
- One-click status progression ('Start Reading', 'Mark Completed')
"""

import streamlit as st
from datetime import datetime, date
import db.repository as repo
from tools.planner_tool import schedule_reading_task
from ui.components.cards import render_page_header, render_empty_state, get_status_badge


def render_planner_view():
    """Render the Reading Planner task management board."""
    render_page_header(
        title="Reading Planner",
        subtitle="Paced Reading Schedules, Task Management, and Milestone Tracking",
        badge_text="Study Cadence",
    )

    plans = repo.list_reading_plans()
    all_papers = repo.list_papers(limit=200)

    # 1. Pacing & Progress Metrics
    completed_count = len([p for p in plans if p.get("plan_status") == "completed"])
    total_count = len(plans)
    pct = int((completed_count / total_count * 100)) if total_count else 0

    st.markdown(
        f"""
        <div class="sf-card" style="margin-bottom: 1.5rem;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.6rem;">
                <span style="font-size: 0.9rem; font-weight: 600; color: #F8FAFC;">Study Cadence Progress</span>
                <span style="font-size: 0.85rem; color: #14B8A6; font-weight: 700;">{completed_count} of {total_count} Tasks Completed ({pct}%)</span>
            </div>
            <div style="background-color: #1F293D; border-radius: 9999px; height: 8px; overflow: hidden;">
                <div style="background-color: #14B8A6; width: {pct}%; height: 100%; border-radius: 9999px;"></div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 2. Schedule New Reading Task Form
    with st.expander("➕ Schedule a Paper for Reading", expanded=False):
        if not all_papers:
            st.info("No papers available in library to schedule.")
        else:
            paper_choices = {p["id"]: p["title"] for p in all_papers}
            target_paper_id = st.selectbox(
                "Paper",
                options=list(paper_choices.keys()),
                format_func=lambda x: paper_choices[x],
                key="plan_paper_choice",
            )
            col_d, col_p, col_m = st.columns([1, 1, 1])
            with col_d:
                target_date = st.date_input("Target Completion Date", value=date.today(), key="plan_date_input")
            with col_p:
                priority = st.selectbox("Priority", options=["low", "medium", "high"], index=1, key="plan_prio_input")
            with col_m:
                duration = st.number_input("Estimated Minutes", min_value=10, max_value=240, value=30, step=5, key="plan_dur_input")

            task_notes = st.text_input("Study Goal / Focus Notes", placeholder="e.g. Focus on Section 3 mathematical formulation", key="plan_notes_input")

            if st.button("📅 Add Reading Task", type="primary"):
                try:
                    schedule_reading_task(
                        paper_id=target_paper_id,
                        scheduled_date=target_date.isoformat(),
                        priority=priority,
                        estimated_minutes=int(duration),
                        notes=task_notes,
                    )
                    st.success("Reading task scheduled successfully!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Failed to schedule reading task: {str(exc)}")

    # 3. Tri-Column Task Board
    to_read = [p for p in plans if p.get("plan_status") == "pending"]
    in_progress = [p for p in plans if p.get("plan_status") == "in_progress"]
    completed = [p for p in plans if p.get("plan_status") == "completed"]

    c1, c2, c3 = st.columns(3)

    # Column 1: To Read
    with c1:
        st.markdown(f"#### 📋 To Read ({len(to_read)})")
        if not to_read:
            st.caption("No pending reading tasks.")
        for task in to_read:
            with st.container():
                st.markdown(
                    f"""
                    <div class="sf-card">
                        <div style="font-weight: 700; font-size: 0.9rem; color: #F8FAFC; margin-bottom: 0.3rem;">
                            {task['title']}
                        </div>
                        <div style="font-size: 0.75rem; color: #94A3B8; margin-bottom: 0.4rem;">
                            ⏱️ {task.get('estimated_minutes', 30)}m | 📅 Due: {task.get('scheduled_date', 'N/A')}
                        </div>
                        <div style="font-size: 0.75rem; margin-bottom: 0.4rem;">
                            Priority: <span class="sf-badge sf-badge-amber">{task.get('priority', 'medium')}</span>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                if st.button("Start Reading ▶", key=f"start_{task['plan_id']}", use_container_width=True):
                    repo.update_reading_plan_status(task["plan_id"], "in_progress", progress_percent=25)
                    repo.update_paper_status(task["paper_id"], "reading")
                    st.rerun()

    # Column 2: In Progress
    with c2:
        st.markdown(f"#### 📖 In Progress ({len(in_progress)})")
        if not in_progress:
            st.caption("No papers currently in progress.")
        for task in in_progress:
            with st.container():
                st.markdown(
                    f"""
                    <div class="sf-card" style="border-color: #6366F1;">
                        <div style="font-weight: 700; font-size: 0.9rem; color: #F8FAFC; margin-bottom: 0.3rem;">
                            {task['title']}
                        </div>
                        <div style="font-size: 0.75rem; color: #94A3B8; margin-bottom: 0.4rem;">
                            ⏱️ {task.get('estimated_minutes', 30)}m | 📅 Due: {task.get('scheduled_date', 'N/A')}
                        </div>
                        <div style="font-size: 0.75rem; color: #CBD5E1; margin-bottom: 0.4rem;">
                            {task.get('notes') or 'Studying paper...'}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                if st.button("✓ Mark Done", key=f"done_{task['plan_id']}", type="primary", use_container_width=True):
                    repo.update_reading_plan_status(task["plan_id"], "completed", progress_percent=100)
                    repo.update_paper_status(task["paper_id"], "analyzed")
                    st.rerun()

    # Column 3: Completed
    with c3:
        st.markdown(f"#### ✅ Completed ({len(completed)})")
        if not completed:
            st.caption("No completed reading tasks yet.")
        for task in completed:
            with st.container():
                st.markdown(
                    f"""
                    <div class="sf-card" style="opacity: 0.85;">
                        <div style="font-weight: 600; font-size: 0.85rem; color: #94A3B8; text-decoration: line-through;">
                            {task['title']}
                        </div>
                        <div style="font-size: 0.72rem; color: #14B8A6; margin-top: 0.3rem;">
                            Completed: {task.get('completed_at', '')[:10] if task.get('completed_at') else 'Finished'}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
