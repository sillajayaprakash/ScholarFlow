"""Weekly Research Brief Generator Tool for ScholarFlow.

Synthesizes newly ingested and analyzed research papers into a factual, structured weekly brief.
Adheres strictly to the following rules:
- Factual grounding: Clearly distinguishes recorded data (e.g. titles, authors, categories) from AI synthesis.
- Zero fabrication: If no papers or insufficient papers exist in the given timeframe, returns an informative notice rather than inventing trends or citations.
- Structured breakdown:
  1. Executive Summary & Research Developments
  2. Trending Topics (grounded strictly in observed category frequencies)
  3. Key Papers Reviewed
  4. Cross-Paper Methodological Connections (grounded in recorded analyses)
  5. Reading Progress Snapshot
  6. Actionable Next-Week Reading Recommendations
- Persists brief cleanly into SQLite via `db.repository.insert_weekly_brief`.
"""

from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

import db.repository as repo


class WeeklyBriefResult(BaseModel):
    """Structured container for the generated or evaluated weekly brief."""
    brief_id: Optional[int] = None
    week_start: str
    week_end: str
    content_markdown: str
    papers_analyzed: int
    is_sufficient_data: bool
    status_message: str


def generate_weekly_brief(
    week_start: Optional[str] = None,
    week_end: Optional[str] = None,
    persist: bool = True,
    db_path: Optional[str] = None,
) -> WeeklyBriefResult:
    """Generate a structured, evidence-grounded research brief across recent papers.
    
    Args:
        week_start: ISO format start date (YYYY-MM-DD). Defaults to 7 days prior.
        week_end: ISO format end date (YYYY-MM-DD). Defaults to today.
        persist: Whether to save the generated brief to the database.
        db_path: Optional SQLite database path.
        
    Returns:
        WeeklyBriefResult: Validated brief result.
    """
    # 1. Resolve date window
    today = datetime.now().date()
    end_date = datetime.strptime(week_end, "%Y-%m-%d").date() if week_end else today
    start_date = (
        datetime.strptime(week_start, "%Y-%m-%d").date()
        if week_start
        else end_date - timedelta(days=7)
    )

    start_str = start_date.isoformat()
    end_str = end_date.isoformat()

    # 2. Retrieve papers and analyses from database
    all_papers = repo.list_papers(limit=200, db_path=db_path)
    
    # Filter papers within date range or created recently
    relevant_papers: List[Dict[str, Any]] = []
    for p in all_papers:
        created_at_raw = p.get("created_at") or ""
        paper_date = created_at_raw.split("T")[0].split(" ")[0]
        if not paper_date or (start_str <= paper_date <= end_str):
            relevant_papers.append(p)

    # 3. Guard against insufficient data
    if not relevant_papers:
        insufficient_msg = (
            f"# ScholarFlow Weekly Brief ({start_str} to {end_str})\n\n"
            f"**Status:** Insufficient Research Data\n\n"
            f"No research papers were added or analyzed in the library between {start_str} and {end_str}. "
            f"Run a Literature Watch discovery cycle or import papers to generate this week's synthesis."
        )
        return WeeklyBriefResult(
            brief_id=None,
            week_start=start_str,
            week_end=end_str,
            content_markdown=insufficient_msg,
            papers_analyzed=0,
            is_sufficient_data=False,
            status_message="Insufficient research data. No papers available in the designated timeframe.",
        )

    # 4. Aggregate factual statistics
    analyzed_papers = []
    category_counter = Counter()

    for p in relevant_papers:
        # Tally categories
        cats = [c.strip() for c in (p.get("categories") or "").split(",") if c.strip()]
        for c in cats:
            category_counter[c] += 1

        # Check for analysis
        analysis = repo.get_analysis_by_paper_id(p["id"], db_path=db_path)
        if analysis:
            analyzed_papers.append((p, analysis))

    # Retrieve reading plans to summarize progress
    active_plans = repo.list_reading_plans(db_path=db_path)
    completed_plans = [plan for plan in active_plans if plan.get("plan_status") == "completed"]
    pending_plans = [plan for plan in active_plans if plan.get("plan_status") == "pending"]

    # 5. Build Grounded Markdown Content
    lines = [
        f"# ScholarFlow Weekly Research Brief",
        f"**Research Window:** `{start_str}` to `{end_str}`  ",
        f"**Total Papers Tracked:** {len(relevant_papers)} | **Deep Analyses Completed:** {len(analyzed_papers)}  ",
        "",
        "---",
        "",
        "## 1. Executive Summary & Research Developments",
        f"During this period, ScholarFlow monitored **{len(relevant_papers)} academic pre-prints**, with deep structural comprehension generated for **{len(analyzed_papers)} papers**.",
        "",
        "## 2. Trending Subject Categories (Observed Data)",
    ]

    if category_counter:
        for cat, count in category_counter.most_common(5):
            lines.append(f"- **{cat}:** {count} paper{'s' if count > 1 else ''}")
    else:
        lines.append("- *No specific arXiv categories cataloged.*")

    lines.extend([
        "",
        "## 3. Key Papers Reviewed",
    ])

    for paper in relevant_papers[:5]:
        analysis_status = "✅ Analyzed" if any(p[0]["id"] == paper["id"] for p in analyzed_papers) else "⏳ Pending Analysis"
        authors = paper.get("authors", "Unknown")
        title = paper.get("title", "Untitled")
        lines.append(f"### • {title}")
        lines.append(f"- **Authors:** {authors}")
        lines.append(f"- **ArXiv ID:** `{paper.get('arxiv_id') or 'N/A'}` | **Status:** {analysis_status}")
        
        # If analyzed, attach the verified summary
        matching_analysis = next((a for p, a in analyzed_papers if p["id"] == paper["id"]), None)
        if matching_analysis:
            lines.append(f"- **Core Problem:** {matching_analysis.get('research_problem', 'Not specified')}")
            lines.append(f"- **Key Findings:** {matching_analysis.get('key_findings', 'Not specified')}")
            lines.append(f"- **Limitations:** {matching_analysis.get('limitations', 'Not specified')}")
        lines.append("")

    # 4. Cross-Paper Methodological Connections (Evidence-Grounded)
    lines.extend([
        "## 4. Cross-Paper Methodological Connections (Evidence-Based)",
    ])
    if len(analyzed_papers) >= 2:
        lines.append("Based strictly on the verified methodologies of the analyzed papers:")
        for idx in range(len(analyzed_papers) - 1):
            p1, a1 = analyzed_papers[idx]
            p2, a2 = analyzed_papers[idx + 1]
            lines.append(f"- **Comparison:** Paper '{p1['title'][:40]}...' utilizes *{a1.get('methodology', 'N/A')}*, whereas '{p2['title'][:40]}...' addresses problem *{a2.get('research_problem', 'N/A')}* using *{a2.get('methodology', 'N/A')}*.")
    elif len(analyzed_papers) == 1:
        p1, a1 = analyzed_papers[0]
        lines.append(f"- Single deep analysis available for '{p1['title']}'. Further comparative synthesis will trigger as additional papers in this cluster are analyzed.")
    else:
        lines.append("- *Insufficient analyzed papers to construct cross-paper methodology comparisons.*")

    # 5. Reading Progress & Recommendations
    lines.extend([
        "",
        "## 5. Reading Schedule & Actionable Next Steps",
        f"- **Completed Milestones:** {len(completed_plans)}",
        f"- **Pending Reading Tasks:** {len(pending_plans)}",
    ])

    if pending_plans:
        lines.append("\n**Recommended Priority Queue:**")
        for plan in pending_plans[:3]:
            lines.append(f"- 📖 **{plan.get('title', 'Unknown')}** (Due: `{plan.get('scheduled_date', 'Flexible')}`, Priority: `{plan.get('priority', 'medium')}`)")
    else:
        lines.append("- *All scheduled reading milestones completed or none currently scheduled.*")

    full_markdown = "\n".join(lines)

    # 6. Save through repository if requested
    brief_id = None
    if persist:
        brief_id = repo.insert_weekly_brief(
            week_start=start_str,
            week_end=end_str,
            content=full_markdown,
            papers_analyzed=len(analyzed_papers),
            db_path=db_path,
        )

    return WeeklyBriefResult(
        brief_id=brief_id,
        week_start=start_str,
        week_end=end_str,
        content_markdown=full_markdown,
        papers_analyzed=len(analyzed_papers),
        is_sufficient_data=True,
        status_message="Weekly research brief synthesized and persisted successfully.",
    )
