"""Reading Planner Tool for ScholarFlow.

Creates and schedules reading milestones for papers in the research library.
Supports:
- Priority levels: 'low', 'medium', 'high'
- Date validation (ISO format YYYY-MM-DD)
- Estimated reading duration calculation (based on abstract word count or user input)
- Safe database insertion via `db.repository`
"""

from datetime import datetime, date
import re
from typing import Optional
from pydantic import BaseModel, Field

import db.repository as repo


class ReadingTask(BaseModel):
    """Structured representation of a scheduled reading task."""
    plan_id: int
    paper_id: int
    scheduled_date: str
    priority: str
    status: str
    estimated_minutes: int
    notes: Optional[str] = None


def estimate_reading_time_minutes(abstract: Optional[str], default_minutes: int = 30) -> int:
    """Calculate an estimated reading duration based on abstract length or return default.
    
    Standard academic reading rate: ~100-150 words per minute for dense scholarly text,
    plus standard 20-30 minutes for full paper comprehension.
    """
    if not abstract:
        return default_minutes
    word_count = len(re.findall(r"\w+", abstract))
    if word_count < 100:
        return 20
    elif word_count < 300:
        return 30
    else:
        return 45


def schedule_reading_task(
    paper_id: int,
    scheduled_date: str,
    priority: str = "medium",
    estimated_minutes: Optional[int] = None,
    notes: Optional[str] = None,
    db_path: Optional[str] = None,
) -> ReadingTask:
    """Schedule a reading milestone for a library paper.
    
    Args:
        paper_id: Primary key of existing paper in library.
        scheduled_date: Target date formatted as YYYY-MM-DD.
        priority: 'low', 'medium', or 'high'.
        estimated_minutes: Optional explicit duration in minutes.
        notes: Optional study notes or milestone goal.
        db_path: Optional SQLite database path.
        
    Returns:
        ReadingTask: Validated representation of the created reading plan.
        
    Raises:
        ValueError: If paper does not exist, date is invalid, or priority is unrecognized.
    """
    # 1. Verify paper exists in database
    paper = repo.get_paper_by_id(paper_id, db_path=db_path)
    if not paper:
        raise ValueError(f"Paper with ID {paper_id} does not exist in library.")

    # 2. Validate date format
    try:
        parsed_date = datetime.strptime(scheduled_date.strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"Invalid date format '{scheduled_date}'. Must be YYYY-MM-DD.")

    # 3. Validate priority
    clean_priority = priority.strip().lower()
    if clean_priority not in {"low", "medium", "high"}:
        raise ValueError(f"Invalid priority '{priority}'. Must be 'low', 'medium', or 'high'.")

    # 4. Compute duration if not provided
    duration = (
        int(estimated_minutes)
        if estimated_minutes is not None and estimated_minutes > 0
        else estimate_reading_time_minutes(paper.get("abstract"))
    )

    # 5. Persist through repository
    plan_id = repo.create_reading_plan(
        paper_id=paper_id,
        scheduled_date=parsed_date.isoformat(),
        priority=clean_priority,
        status="pending",
        estimated_minutes=duration,
        progress_percent=0,
        notes=notes.strip() if notes else None,
        db_path=db_path,
    )

    return ReadingTask(
        plan_id=plan_id,
        paper_id=paper_id,
        scheduled_date=parsed_date.isoformat(),
        priority=clean_priority,
        status="pending",
        estimated_minutes=duration,
        notes=notes.strip() if notes else None,
    )
