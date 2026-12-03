"""OpenAlex API client for Scholark-1."""

import os

import httpx
from apis import make_request
from apis.errors import SourceUnavailable, RateLimited

BASE_URL = "https://api.openalex.org/works"


def _reconstruct_abstract(inverted_index: dict | None) -> str:
    """Reconstruct abstract from OpenAlex inverted index format."""
    if not inverted_index:
        return "Not available"
    word_positions = []
    for word, positions in inverted_index.items():
        for pos in positions:
            word_positions.append((pos, word))
    word_positions.sort()
    return " ".join(word for _, word in word_positions)


async def is_retracted(doi: str) -> bool | None:
    """Check whether OpenAlex marks a DOI as retracted.

    Returns True/False, or None when the status could not be determined
    (work not in OpenAlex, or OpenAlex unavailable). Uses a select query so
    the response is tiny.
    """
    try:
        data = await _call_api(f"{BASE_URL}/doi:{doi}", params={"select": "is_retracted"})
    except (SourceUnavailable, RateLimited):
        return None
    if not data or "is_retracted" not in data:
        return None
    return bool(data["is_retracted"])


def format_paper(work: dict, compact: bool = False) -> str:
    """Format an OpenAlex work into human-readable text with source attribution."""
    title = work.get("title") or "No title"
    authorships = work.get("authorships") or []
    authors = ", ".join(
        a.get("author", {}).get("display_name", "Unknown") for a in authorships
    )
    year = work.get("publication_year") or "Year unknown"
    raw_doi = work.get("doi") or ""
    doi = raw_doi.replace("https://doi.org/", "") if raw_doi else "Not available"
    location = work.get("primary_location") or {}
    source = location.get("source") or {}
    venue = source.get("display_name") or "Not available"
    citations = work.get("cited_by_count", "Unknown")
    oa = work.get("open_access") or {}
    is_open = "Yes" if oa.get("is_oa") else "No"

    lines = [f"**{title}**"]
    if work.get("is_retracted"):
        lines.append("  ⚠ RETRACTED (per OpenAlex). Do not cite as valid evidence.")
    if work.get("type") == "preprint":
        lines.append("  Type: preprint (not peer reviewed)")
    lines.extend([
        f"  Authors: {authors or 'Not available'}",
        f"  Year: {year}",
        f"  DOI: {doi}",
        f"  Venue: {venue}",
        f"  Citations: {citations}",
        f"  Open Access: {is_open}",
    ])
    if not compact:
        abstract = _reconstruct_abstract(work.get("abstract_inverted_index"))
        lines.append(f"  Abstract: {abstract}")
    lines.append("  [Source: OpenAlex]")
    return "\n".join(lines)


def _auth_headers() -> dict | None:
    """Bearer header for OPENALEX_API_KEY, read at call time.

    OpenAlex replaced the mailto polite pool with API keys in 2026 and now
    ignores mailto. A free key raises the daily budget tenfold. A header
    keeps the key out of URLs and logs.
    """
    key = os.environ.get("OPENALEX_API_KEY", "").strip()
    return {"Authorization": f"Bearer {key}"} if key else None


def _error_reason(response) -> str:
    """The 'reason' or 'error' field of an OpenAlex error body, if any."""
    try:
        body = response.json()
    except Exception:
        return ""
    if not isinstance(body, dict):
        return ""
    return str(body.get("reason") or body.get("error") or "")


async def _call_api(url, params=None):
    """Call make_request, translate HTTP errors to custom exceptions."""
    try:
        return await make_request(url, headers=_auth_headers(), params=params)
    except httpx.HTTPStatusError as e:
        status = e.response.status_code
        reason = _error_reason(e.response)
        if status == 429:
            if "daily_budget" in reason:
                raise SourceUnavailable(
                    "OpenAlex",
                    "daily budget used up (resets at midnight UTC). "
                    "A free OPENALEX_API_KEY raises it tenfold",
                )
            raise RateLimited("OpenAlex")
        if "key_not_activated" in reason:
            raise SourceUnavailable(
                "OpenAlex",
                "OPENALEX_API_KEY is not activated yet. Click the link OpenAlex emailed you",
            )
        if status in (401, 403) and _auth_headers():
            raise SourceUnavailable(
                "OpenAlex", f"HTTP {status}, check OPENALEX_API_KEY"
            )
        raise SourceUnavailable("OpenAlex", f"HTTP {status}")


async def search(query: str, limit: int = 10, compact: bool = False) -> str:
    """Search OpenAlex for papers matching query."""
    if not query.strip():
        raise SourceUnavailable("OpenAlex", "empty query")

    data = await _call_api(
        BASE_URL,
        params={"search": query, "per_page": limit},
    )

    if not data or not data.get("results"):
        raise SourceUnavailable("OpenAlex", "no results")

    results = [format_paper(work, compact=compact) for work in data["results"]]
    return "\n\n".join(results)


async def get_paper_details(doi: str) -> str:
    """Fetch detailed metadata for a paper by DOI from OpenAlex."""
    data = await _call_api(f"{BASE_URL}/doi:{doi}")

    if not data:
        raise SourceUnavailable("OpenAlex", f"no data for DOI '{doi}'")

    return format_paper(data)


async def search_by_topic(
    topic: str,
    year_start: int | None = None,
    year_end: int | None = None,
    limit: int = 10,
    compact: bool = False,
) -> str:
    """Search by topic with optional year filtering."""
    if not topic.strip():
        raise SourceUnavailable("OpenAlex", "empty topic")

    params = {"search": topic, "per_page": limit}

    if year_start is not None and year_end is not None:
        params["filter"] = f"publication_year:{year_start}-{year_end}"
    elif year_start is not None:
        params["filter"] = f"publication_year:{year_start}-"
    elif year_end is not None:
        params["filter"] = f"publication_year:-{year_end}"

    data = await _call_api(BASE_URL, params=params)

    if not data or not data.get("results"):
        raise SourceUnavailable("OpenAlex", "no results for this topic")

    results = [format_paper(work, compact=compact) for work in data["results"]]
    return "\n\n".join(results)
