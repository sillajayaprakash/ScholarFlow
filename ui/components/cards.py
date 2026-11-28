"""Reusable presentation components for the ScholarFlow desktop UI."""

import streamlit as st
from typing import Optional


def render_page_header(title: str, subtitle: Optional[str] = None, badge_text: Optional[str] = None):
    """Render a standardized page title and description header."""
    badge_html = f'<span class="sf-badge sf-badge-indigo" style="margin-left: 0.6rem;">{badge_text}</span>' if badge_text else ""
    st.markdown(
        f"""
        <div class="sf-header">
            <h2>{title}{badge_html}</h2>
            {f'<p>{subtitle}</p>' if subtitle else ''}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_metric_card(title: str, value: str | int, subtitle: Optional[str] = None, border_color: Optional[str] = None):
    """Render a styled compact KPI card."""
    border_style = f"border-color: {border_color};" if border_color else ""
    st.markdown(
        f"""
        <div class="sf-metric" style="{border_style}">
            <div class="sf-metric-title">{title}</div>
            <div class="sf-metric-value">{value}</div>
            {f'<div class="sf-metric-sub">{subtitle}</div>' if subtitle else ''}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_empty_state(icon: str, title: str, description: str, action_text: Optional[str] = None):
    """Display a clean empty state card when no records exist."""
    st.markdown(
        f"""
        <div class="sf-card" style="text-align: center; padding: 2.5rem 1.5rem;">
            <div style="font-size: 2.2rem; margin-bottom: 0.6rem;">{icon}</div>
            <h3 style="color: #F8FAFC; margin-bottom: 0.4rem; font-size: 1.15rem;">{title}</h3>
            <p style="color: #94A3B8; font-size: 0.9rem; max-width: 480px; margin: 0 auto 1rem auto;">
                {description}
            </p>
            {f'<p style="color: #6366F1; font-size: 0.85rem; font-weight: 600;">{action_text}</p>' if action_text else ''}
        </div>
        """,
        unsafe_allow_html=True,
    )


def get_status_badge(status: str) -> str:
    """Return an HTML badge corresponding to a paper or agent status."""
    st_clean = status.lower()
    if st_clean in ("analyzed", "completed", "success"):
        return f'<span class="sf-badge sf-badge-teal">{status}</span>'
    elif st_clean in ("reading", "running", "in_progress"):
        return f'<span class="sf-badge sf-badge-indigo">{status}</span>'
    elif st_clean in ("unread", "pending", "discovered", "idle"):
        return f'<span class="sf-badge sf-badge-muted">{status}</span>'
    elif st_clean in ("warning", "uncertain"):
        return f'<span class="sf-badge sf-badge-amber">{status}</span>'
    elif st_clean in ("stopped", "failed", "error", "cancelled"):
        return f'<span class="sf-badge sf-badge-crimson">{status}</span>'
    return f'<span class="sf-badge sf-badge-muted">{status}</span>'
