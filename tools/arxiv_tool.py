"""ArXiv search tool for ScholarFlow.

Queries the official arXiv public API (Atom XML protocol) to search and retrieve pre-print metadata.
Enforces:
- Hard-bounded batch limits (default 5, maximum 10)
- Rate-limiting (minimum 3.0s delay between external requests)
- Timeout handling & robust XML parsing
- Clean Pydantic model validation
- Read-only behavior (never writes directly to SQLite)
"""

import time
import re
from typing import List, Optional
import xmltodict
import requests
from pydantic import BaseModel, Field, HttpUrl

# arXiv API base URL
ARXIV_API_URL = "http://export.arxiv.org/api/query"

# Minimum delay between successive requests to respect arXiv guidelines
MIN_REQUEST_INTERVAL_SECONDS = 3.0
_last_request_timestamp: float = 0.0


class ArxivPaperMetadata(BaseModel):
    """Pydantic model representing structured paper metadata parsed from arXiv."""
    arxiv_id: str = Field(description="Unique arXiv ID, e.g., '2310.03762' or '2310.03762v1'")
    title: str = Field(description="Normalized paper title without newlines")
    authors: str = Field(description="Comma-separated author names")
    abstract: str = Field(description="Paper abstract text cleaned of excess whitespace")
    published_date: Optional[str] = Field(default=None, description="ISO 8601 published date")
    updated_date: Optional[str] = Field(default=None, description="ISO 8601 updated date")
    categories: str = Field(default="", description="Comma-separated category tags, e.g. 'cs.AI, cs.CL'")
    paper_url: str = Field(description="Web landing page URL")
    pdf_url: str = Field(description="Direct PDF download URL")


class ArxivSearchResult(BaseModel):
    """Structured response container for arXiv search queries."""
    query: str
    total_results_returned: int
    papers: List[ArxivPaperMetadata] = Field(default_factory=list)
    error_message: Optional[str] = None


def _clean_text(text: Optional[str]) -> str:
    """Normalize text by stripping whitespace and replacing consecutive newlines."""
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def _extract_arxiv_id(id_uri: str) -> str:
    """Extract clean canonical arXiv ID from entry ID URI.
    
    Example: 'http://arxiv.org/abs/2310.03762v1' -> '2310.03762'
    """
    cleaned = id_uri.strip()
    match = re.search(r"arxiv\.org/abs/([0-9]+\.[0-9]+(?:v[0-9]+)?)", cleaned)
    if match:
        raw_id = match.group(1)
        # Strip version suffix (e.g. 'v1') to keep canonical ID
        return re.sub(r"v\d+$", "", raw_id)
    # Fallback to last path segment
    segment = cleaned.split("/")[-1]
    return re.sub(r"v\d+$", "", segment)


def _enforce_rate_limit():
    """Ensure at least MIN_REQUEST_INTERVAL_SECONDS has elapsed since last request."""
    global _last_request_timestamp
    elapsed = time.time() - _last_request_timestamp
    if elapsed < MIN_REQUEST_INTERVAL_SECONDS:
        time.sleep(MIN_REQUEST_INTERVAL_SECONDS - elapsed)
    _last_request_timestamp = time.time()


def search_arxiv(
    query: str,
    categories: Optional[List[str]] = None,
    max_results: int = 5,
    sort_by: str = "submittedDate",
    sort_order: str = "descending",
    timeout_seconds: float = 30.0,
    session: Optional[requests.Session] = None,
) -> ArxivSearchResult:
    """Query official arXiv API and return validated structured paper metadata.
    
    Args:
        query: Search keywords or topic phrase.
        categories: Optional list of arXiv categories, e.g. ['cs.AI', 'cs.CL'].
        max_results: Max papers to return (clamped between 1 and 10).
        sort_by: Field to sort by ('relevance', 'lastUpdatedDate', 'submittedDate').
        sort_order: 'ascending' or 'descending'.
        timeout_seconds: HTTP request timeout limit.
        session: Optional custom requests Session for dependency injection/mocking.
        
    Returns:
        ArxivSearchResult: Validated container with papers or error explanation.
    """
    # Enforce strict bounded autonomy limit: 1 to 10
    bounded_max = max(1, min(int(max_results), 10))
    clean_query = query.strip()
    
    if not clean_query and not categories:
        return ArxivSearchResult(
            query=clean_query,
            total_results_returned=0,
            error_message="Query string or category filter is required."
        )

    # Build search_query expression
    query_parts = []
    if clean_query:
        query_parts.append(f'all:"{clean_query}"')
    if categories:
        cat_expr = " OR ".join([f"cat:{c.strip()}" for c in categories if c.strip()])
        if cat_expr:
            query_parts.append(f"({cat_expr})")
            
    final_search_query = " AND ".join(query_parts) if query_parts else 'all:"AI"'

    params = {
        "search_query": final_search_query,
        "start": 0,
        "max_results": bounded_max,
        "sortBy": sort_by,
        "sortOrder": sort_order,
    }

    # Enforce polite request pacing
    _enforce_rate_limit()

    http_client = session if session is not None else requests

    try:
        response = http_client.get(
            ARXIV_API_URL,
            params=params,
            timeout=timeout_seconds,
            headers={"User-Agent": "ScholarFlow/1.0 (Academic Research Assistant)"}
        )
        response.raise_for_status()
    except requests.exceptions.Timeout:
        return ArxivSearchResult(
            query=clean_query,
            total_results_returned=0,
            error_message=f"Request to arXiv API timed out after {timeout_seconds} seconds."
        )
    except requests.exceptions.RequestException as exc:
        return ArxivSearchResult(
            query=clean_query,
            total_results_returned=0,
            error_message=f"Network error querying arXiv API: {str(exc)}"
        )

    # Parse XML response
    try:
        parsed_xml = xmltodict.parse(response.text)
    except Exception as exc:
        return ArxivSearchResult(
            query=clean_query,
            total_results_returned=0,
            error_message=f"Failed to parse XML response from arXiv: {str(exc)}"
        )

    feed = parsed_xml.get("feed", {})
    entries = feed.get("entry", [])
    
    # Handle single result vs list of results
    if isinstance(entries, dict):
        entries = [entries]
    elif not isinstance(entries, list):
        entries = []

    parsed_papers: List[ArxivPaperMetadata] = []

    for entry in entries[:bounded_max]:
        try:
            entry_id = entry.get("id", "")
            arxiv_id = _extract_arxiv_id(entry_id)
            title = _clean_text(entry.get("title", "Untitled"))
            abstract = _clean_text(entry.get("summary", ""))
            published = entry.get("published", "")
            updated = entry.get("updated", "")

            # Extract authors
            authors_data = entry.get("author", [])
            if isinstance(authors_data, dict):
                authors_data = [authors_data]
            author_names = [a.get("name", "") for a in authors_data if isinstance(a, dict) and a.get("name")]
            authors_str = ", ".join(author_names) if author_names else "Unknown Authors"

            # Extract categories
            cats_data = entry.get("category", [])
            if isinstance(cats_data, dict):
                cats_data = [cats_data]
            cat_list = [c.get("@term", "") for c in cats_data if isinstance(c, dict) and c.get("@term")]
            categories_str = ", ".join(cat_list) if cat_list else ""

            # Extract links
            links = entry.get("link", [])
            if isinstance(links, dict):
                links = [links]
            paper_url = entry_id
            pdf_url = ""
            for link in links:
                if isinstance(link, dict):
                    href = link.get("@href", "")
                    title_attr = link.get("@title", "")
                    rel = link.get("@rel", "")
                    if title_attr == "pdf" or "pdf" in href:
                        pdf_url = href
                    elif rel == "alternate" and href:
                        paper_url = href

            if not pdf_url and arxiv_id:
                pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"

            paper_meta = ArxivPaperMetadata(
                arxiv_id=arxiv_id,
                title=title,
                authors=authors_str,
                abstract=abstract,
                published_date=published,
                updated_date=updated,
                categories=categories_str,
                paper_url=paper_url,
                pdf_url=pdf_url,
            )
            parsed_papers.append(paper_meta)
        except Exception:
            # Skip individually malformed entries without failing the whole batch
            continue

    return ArxivSearchResult(
        query=clean_query,
        total_results_returned=len(parsed_papers),
        papers=parsed_papers,
    )
