"""Persistent left sidebar navigation and global agent emergency STOP control."""

import streamlit as st
from agent.controller import AgentStatus, SafetyController


def render_sidebar(controller: SafetyController) -> str:
    """Render the fixed left sidebar with branding, navigation, and live emergency STOP button.
    
    Returns:
        str: Selected screen name.
    """
    with st.sidebar:
        # Branding
        st.markdown(
            """
            <div style="margin-bottom: 1.5rem; padding-bottom: 0.8rem; border-bottom: 1px solid #1F293D;">
                <div style="display: flex; align-items: center; gap: 0.6rem;">
                    <span style="font-size: 1.8rem;">🎓</span>
                    <div>
                        <div style="font-size: 1.25rem; font-weight: 700; color: #F8FAFC; letter-spacing: -0.02em;">ScholarFlow</div>
                        <div style="font-size: 0.75rem; color: #94A3B8;">Track 3: Autonomous Agent</div>
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # Agent Live Status Banner
        metrics = controller.get_current_metrics()
        current_status = metrics.status if metrics else AgentStatus.IDLE

        status_class = "sf-badge-muted"
        if current_status == AgentStatus.RUNNING:
            status_class = "sf-badge-teal"
        elif current_status == AgentStatus.STOPPED or current_status == AgentStatus.FAILED:
            status_class = "sf-badge-crimson"

        st.markdown(
            f"""
            <div class="sf-card" style="padding: 0.9rem; margin-bottom: 1.2rem;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.4rem;">
                    <span style="font-size: 0.8rem; color: #94A3B8; font-weight: 600;">AGENT STATUS</span>
                    <span class="sf-badge {status_class}">{current_status.value}</span>
                </div>
                <div style="font-size: 0.8rem; color: #CBD5E1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
                    {metrics.current_step if metrics else 'System ready for workflows'}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # Emergency STOP Control (Live Kill Switch)
        is_running = current_status == AgentStatus.RUNNING
        if st.button("🛑 EMERGENCY STOP", disabled=not is_running, use_container_width=True, type="secondary"):
            controller.emergency_stop("Emergency STOP button clicked in sidebar")
            st.warning("Cancellation requested. Halting active workflows...")
            st.rerun()

        st.markdown("<div style='margin-top: 1rem;'></div>", unsafe_allow_html=True)

        # 7-Screen Navigation Menu
        pages = [
            "📊 Dashboard",
            "🔭 Literature Watch",
            "📚 Research Library",
            "📄 Paper Details",
            "📅 Reading Planner",
            "📰 Weekly Brief",
            "🛡️ Agent Monitor",
        ]

        if "current_screen" not in st.session_state:
            st.session_state.current_screen = pages[0]

        selected_page = st.radio(
            "Navigation",
            options=pages,
            index=pages.index(st.session_state.current_screen) if st.session_state.current_screen in pages else 0,
            label_visibility="collapsed",
        )
        st.session_state.current_screen = selected_page

        # System Status Footer
        st.markdown("<div style='margin-top: 2.5rem;'></div>", unsafe_allow_html=True)
        st.markdown(
            """
            <div style="padding-top: 0.8rem; border-top: 1px solid #1F293D; font-size: 0.72rem; color: #64748B;">
                <div>📦 SQLite: <span style="color: #10B981;">Connected</span></div>
                <div>🛡️ Guardrails: <span style="color: #10B981;">Enforced</span></div>
                <div>🤖 Engine: <span style="color: #818CF8;">Bounded Loop</span></div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        return selected_page
