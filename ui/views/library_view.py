"""Research Library View for ScholarFlow.

Filterable catalog:
- Full-text keyword search across title, authors, abstract
- Category and Status pills ('All', 'unread', 'reading', 'analyzed', 'archived')
- Favorites filter
- Batch actions and deep-dive links
"""

import streamlit as st
import db.repository as repo
from ui.components.cards import render_page_header, render_empty_state, get_status_badge


def render_library_view():
    """Render the Research Library view."""
    render_page_header(
        title="Research Library",
        subtitle="Cataloged Academic Literature, Deep Analyses, and Personal Bookmarks",
        badge_text="Persistent Index",
    )

    # 1. Search & Filter Bar
    c_search, c_status, c_fav = st.columns([2.0, 1.0, 0.8])
    with c_search:
        search_kw = st.text_input("🔍 Full-Text Search", placeholder="Search title, authors, or abstract...", key="lib_search")
    with c_status:
        status_filter = st.selectbox(
            "Status Filter",
            options=["All", "unread", "reading", "analyzed", "archived"],
            index=0,
            key="lib_status_sel",
        )
    with c_fav:
        st.markdown("<div style='margin-top: 1.8rem;'></div>", unsafe_allow_html=True)
        only_fav = st.checkbox("★ Starred Only", value=False, key="lib_fav_check")

    status_arg = None if status_filter == "All" else status_filter
    fav_arg = True if only_fav else None

    # 2. Retrieve Papers
    papers = repo.list_papers(
        status=status_arg,
        is_favorite=fav_arg,
        search_query=search_kw if search_kw.strip() else None,
        limit=100,
    )

    st.markdown(f"<div style='font-size: 0.85rem; color: #94A3B8; margin-bottom: 1rem;'>Showing {len(papers)} papers</div>", unsafe_allow_html=True)

    if not papers:
        render_empty_state(
            icon="📭",
            title="No Matching Papers Found",
            description="No literature matched your search criteria. Try clearing filters or run a Literature Watch sweep.",
            action_text="Library is ready",
        )
        return

    # 3. Paper Catalog Grid
    for paper in papers:
        with st.container():
            is_starred = bool(paper.get("is_favorite", 0))
            star_icon = "★" if is_starred else "☆"

            st.markdown(
                f"""
                <div class="sf-card">
                    <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 0.3rem;">
                        <div style="font-size: 1rem; font-weight: 700; color: #F8FAFC;">
                            <span style="color: #FBBF24; margin-right: 0.4rem;">{star_icon}</span>{paper['title']}
                        </div>
                        <div>
                            {get_status_badge(paper.get('status', 'unread'))}
                        </div>
                    </div>
                    <div style="font-size: 0.8rem; color: #94A3B8; margin-bottom: 0.5rem;">
                        ✍️ {paper.get('authors', 'Unknown')} | 🏷️ {paper.get('categories') or 'General'} | 🆔 <span class="sf-mono">{paper.get('arxiv_id') or 'N/A'}</span>
                    </div>
                    <div style="font-size: 0.82rem; color: #CBD5E1; margin-bottom: 0.8rem; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;">
                        {paper.get('abstract', '')}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            a1, a2, a3, a4 = st.columns([1.2, 1.2, 1.0, 0.8])
            with a1:
                if st.button("📄 View Deep Analysis", key=f"lib_view_{paper['id']}", type="primary", use_container_width=True):
                    st.session_state.selected_paper_id = paper["id"]
                    st.session_state.current_screen = "📄 Paper Details"
                    st.rerun()
            with a2:
                # Status toggle selector
                new_status = st.selectbox(
                    "Update Status",
                    options=["unread", "reading", "analyzed", "archived"],
                    index=["unread", "reading", "analyzed", "archived"].index(paper.get("status", "unread")),
                    key=f"status_sel_{paper['id']}",
                    label_visibility="collapsed",
                )
                if new_status != paper.get("status"):
                    repo.update_paper_status(paper["id"], new_status)
                    st.rerun()
            with a3:
                fav_btn_label = "Unstar" if is_starred else "Star"
                if st.button(fav_btn_label, key=f"lib_fav_{paper['id']}", use_container_width=True):
                    repo.toggle_paper_favorite(paper["id"], not is_starred)
                    st.rerun()
            with a4:
                if st.button("🗑️ Delete", key=f"lib_del_{paper['id']}", use_container_width=True):
                    repo.delete_paper(paper["id"])
                    st.rerun()
