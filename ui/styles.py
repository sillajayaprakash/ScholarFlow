"""CSS styling tokens and layout rules for ScholarFlow dark academic research SaaS theme."""

import streamlit as st

CUSTOM_CSS = """
<style>
/* Main app container background */
.stApp {
    background-color: #0B0F17;
    color: #F8FAFC;
    font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
}

/* Sidebar styling */
[data-testid="stSidebar"] {
    background-color: #131B2A !important;
    border-right: 1px solid #1F293D;
}

[data-testid="stSidebar"] .stMarkdown h1, 
[data-testid="stSidebar"] .stMarkdown h2, 
[data-testid="stSidebar"] .stMarkdown h3 {
    color: #F8FAFC;
}

/* Card surfaces */
.sf-card {
    background-color: #131B2A;
    border: 1px solid #1F293D;
    border-radius: 8px;
    padding: 1.2rem;
    margin-bottom: 1rem;
    transition: border-color 0.15s ease-in-out;
}

.sf-card:hover {
    border-color: #312E81;
}

/* Compact Metric Cards */
.sf-metric {
    background-color: #131B2A;
    border: 1px solid #1F293D;
    border-radius: 8px;
    padding: 1rem 1.2rem;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
}

.sf-metric-title {
    font-size: 0.82rem;
    color: #94A3B8;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    font-weight: 600;
    margin-bottom: 0.4rem;
}

.sf-metric-value {
    font-size: 1.8rem;
    font-weight: 700;
    color: #F8FAFC;
    line-height: 1.2;
}

.sf-metric-sub {
    font-size: 0.8rem;
    color: #14B8A6;
    margin-top: 0.3rem;
}

/* Status Badges */
.sf-badge {
    display: inline-block;
    padding: 0.2rem 0.6rem;
    border-radius: 9999px;
    font-size: 0.75rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
}

.sf-badge-teal {
    background-color: rgba(20, 184, 166, 0.15);
    color: #14B8A6;
    border: 1px solid rgba(20, 184, 166, 0.3);
}

.sf-badge-indigo {
    background-color: rgba(99, 102, 241, 0.15);
    color: #818CF8;
    border: 1px solid rgba(99, 102, 241, 0.3);
}

.sf-badge-amber {
    background-color: rgba(245, 158, 11, 0.15);
    color: #FBBF24;
    border: 1px solid rgba(245, 158, 11, 0.3);
}

.sf-badge-crimson {
    background-color: rgba(239, 68, 68, 0.15);
    color: #F87171;
    border: 1px solid rgba(239, 68, 68, 0.3);
}

.sf-badge-muted {
    background-color: rgba(148, 163, 184, 0.12);
    color: #94A3B8;
    border: 1px solid rgba(148, 163, 184, 0.2);
}

/* Section Header */
.sf-header {
    border-bottom: 1px solid #1F293D;
    padding-bottom: 0.75rem;
    margin-bottom: 1.5rem;
}

.sf-header h2 {
    font-size: 1.4rem;
    font-weight: 700;
    color: #F8FAFC;
    margin: 0;
}

.sf-header p {
    color: #94A3B8;
    font-size: 0.9rem;
    margin: 0.2rem 0 0 0;
}

/* Monospace text */
.sf-mono {
    font-family: "Fira Code", "SF Mono", Consolas, monospace;
    font-size: 0.85rem;
}

/* Custom button states */
button[kind="primary"] {
    background-color: #4F46E5 !important;
    border-color: #4338CA !important;
    color: #FFFFFF !important;
    font-weight: 600 !important;
}

button[kind="primary"]:hover {
    background-color: #6366F1 !important;
    border-color: #4F46E5 !important;
}
</style>
"""


def apply_theme():
    """Inject custom dark theme CSS styles into the current Streamlit view."""
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
