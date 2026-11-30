"""ScholarFlow - Autonomous AI Research & Study Agent.

Main Streamlit Application Entrypoint.
Connects the 7 approved screens to real SQLite persistence, the Safety Controller, and the Autonomous Orchestrator.
"""

import os
import streamlit as st
from dotenv import load_dotenv

# Load environment configuration
load_dotenv()

# Configure a stable, app-root-relative stop-state path unless explicitly overridden.
if not os.getenv("SCHOLARFLOW_STATE_PATH"):
    _APP_ROOT = os.path.dirname(os.path.abspath(__file__))
    os.environ["SCHOLARFLOW_STATE_PATH"] = os.path.join(_APP_ROOT, "scholarflow_state", "stop.flag")

from agent.controller import SafetyController
from agent.orchestrator import ScholarOrchestrator
from db.init_db import initialize_database_lifecycle
from ui.styles import apply_theme
from ui.components.sidebar import render_sidebar
from ui.views.dashboard_view import render_dashboard_view
from ui.views.watch_view import render_watch_view
from ui.views.library_view import render_library_view
from ui.views.details_view import render_details_view
from ui.views.planner_view import render_planner_view
from ui.views.brief_view import render_brief_view
from ui.views.monitor_view import render_monitor_view

# Streamlit Page Config
st.set_page_config(
    page_title="ScholarFlow",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Apply Stitch Dark Academic Theme
apply_theme()

# Ensure database is initialized at the explicit startup boundary.
try:
    initialize_database_lifecycle()
except Exception as _db_exc:  # surface the failure instead of silently continuing
    st.error(f"Database initialization failed: {_db_exc}")
    st.stop()

# Initialize session singleton state for SafetyController and ScholarOrchestrator
if "safety_controller" not in st.session_state:
    st.session_state.safety_controller = SafetyController()

if "orchestrator" not in st.session_state:
    st.session_state.orchestrator = ScholarOrchestrator(
        controller=st.session_state.safety_controller
    )

controller: SafetyController = st.session_state.safety_controller
orchestrator: ScholarOrchestrator = st.session_state.orchestrator

# Render Persistent Left Sidebar
selected_page = render_sidebar(controller)

# Explicit emergency-stop recovery: deliberate, confirmed action only.
# Never cleared automatically on init, run start, completion, or failure.
if controller.is_stopped():
    st.error("Emergency stop is active. All agent actions are blocked.")
    with st.sidebar.expander("Emergency Recovery", expanded=True):
        confirm_reset = st.checkbox(
            "I confirm I want to clear the emergency stop.",
            key="confirm_reset_stop",
        )
        if st.button("Reset Emergency Stop", disabled=not confirm_reset, key="reset_stop_btn"):
            if confirm_reset:
                controller.reset_stop(authorized=True)
                st.success("Emergency stop cleared.")
                st.rerun()

# Route to the Approved 7 Screens
if "Dashboard" in selected_page:
    render_dashboard_view(orchestrator, controller)
elif "Literature Watch" in selected_page:
    render_watch_view(orchestrator, controller)
elif "Research Library" in selected_page:
    render_library_view()
elif "Paper Details" in selected_page:
    render_details_view(orchestrator, controller)
elif "Reading Planner" in selected_page:
    render_planner_view()
elif "Weekly Brief" in selected_page:
    render_brief_view(orchestrator, controller)
elif "Agent Monitor" in selected_page:
    render_monitor_view(controller)
