"""Deduplication tool for ScholarFlow.

Detects duplicate papers before database insertion using:
1. Exact arXiv ID canonical match.
2. Normalized title comparison (case-insensitive, punctuation-stripped, whitespace-collapsed).
3. Fuzzy similarity fallback to flag 'uncertain' matches rather than silently dropping them.

Returns structured decision:
- DecisionType: NEW, DUPLICATE, or UNCERTAIN
- Reason: Clear explanation
- MatchedPaperId: Existing paper ID if duplicate
"""

import re
import difflib
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field

import db.repository as repo


class DedupDecisionType(str, Enum):
    NEW = "new"
    DUPLICATE = "duplicate"
    UNCERTAIN = "uncertain"


class DedupResult(BaseModel):
    """Structured decision output from the deduplication check."""
    decision: DedupDecisionType
    reason: str
    matched_paper_id: Optional[int] = None
    similarity_score: float = Field(default=0.0, description="Normalized title similarity score (0.0 to 1.0)")


def normalize_title(title: str) -> str:
    """Normalize paper title for resilient comparison.
    
    Converts to lowercase, removes all punctuation, and collapses whitespace.
    Example: 'Attention Is All You Need!' -> 'attention is all you need'
    """
    if not title:
        return ""
    # Lowercase
    cleaned = title.lower()
    # Remove punctuation
    cleaned = re.sub(r"[^\w\s]", "", cleaned)
    # Collapse multiple whitespaces
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def check_paper_duplicate(
    title: str,
    arxiv_id: Optional[str] = None,
    db_path: Optional[str] = None,
    similarity_threshold: float = 0.88,
    uncertain_threshold: float = 0.75,
) -> DedupResult:
    """Evaluate whether an incoming paper is new, a duplicate, or uncertain.
    
    Args:
        title: Title of candidate paper.
        arxiv_id: Optional arXiv identifier.
        db_path: Optional SQLite database path.
        similarity_threshold: Score at or above which two titles are declared DUPLICATE.
        uncertain_threshold: Score above which titles are flagged UNCERTAIN for human review.
        
    Returns:
        DedupResult: Structured verdict with decision, score, and explanation.
    """
    cleaned_arxiv_id = arxiv_id.strip() if arxiv_id else None
    
    # 1. Exact arXiv ID check
    if cleaned_arxiv_id:
        existing_paper = repo.get_paper_by_arxiv_id(cleaned_arxiv_id, db_path=db_path)
        if existing_paper:
            return DedupResult(
                decision=DedupDecisionType.DUPLICATE,
                reason=f"Exact match on arXiv ID '{cleaned_arxiv_id}' (Library Paper #{existing_paper['id']}: '{existing_paper['title']}').",
                matched_paper_id=existing_paper["id"],
                similarity_score=1.0,
            )

    norm_target = normalize_title(title)
    if not norm_target:
        return DedupResult(
            decision=DedupDecisionType.NEW,
            reason="Empty title provided; treated as new.",
            similarity_score=0.0,
        )

    # 2. Check existing library papers for title similarity
    existing_papers = repo.list_papers(limit=500, db_path=db_path)
    
    best_match_id = None
    best_score = 0.0
    best_matched_title = ""

    for p in existing_papers:
        existing_norm = normalize_title(p.get("title", ""))
        if not existing_norm:
            continue
        
        # Exact normalized match
        if norm_target == existing_norm:
            return DedupResult(
                decision=DedupDecisionType.DUPLICATE,
                reason=f"Exact match on normalized title (Library Paper #{p['id']}: '{p['title']}').",
                matched_paper_id=p["id"],
                similarity_score=1.0,
            )

        # Compute sequence matcher ratio
        ratio = difflib.SequenceMatcher(None, norm_target, existing_norm).ratio()
        if ratio > best_score:
            best_score = ratio
            best_match_id = p["id"]
            best_matched_title = p["title"]

    # 3. High similarity threshold -> DUPLICATE
    if best_score >= similarity_threshold:
        return DedupResult(
            decision=DedupDecisionType.DUPLICATE,
            reason=f"High title similarity ({best_score:.2f} >= {similarity_threshold}) to Library Paper #{best_match_id} ('{best_matched_title}').",
            matched_paper_id=best_match_id,
            similarity_score=best_score,
        )

    # 4. Moderate similarity threshold -> UNCERTAIN (never silently dropped)
    if best_score >= uncertain_threshold:
        return DedupResult(
            decision=DedupDecisionType.UNCERTAIN,
            reason=f"Moderate title similarity ({best_score:.2f}) to Library Paper #{best_match_id} ('{best_matched_title}'). Flagged for review.",
            matched_paper_id=best_match_id,
            similarity_score=best_score,
        )

    # 5. Clear NEW paper
    return DedupResult(
        decision=DedupDecisionType.NEW,
        reason="No matching arXiv ID or similar title found in library.",
        similarity_score=best_score,
    )
