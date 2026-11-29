"""Crossref API client for Scholark-1."""

import html
import re
import httpx
from apis import make_request, make_request_text, contact_email
from apis.errors import SourceUnavailable, RateLimited

BASE_URL = "https://api.crossref.org/works"

# Date fields of a Crossref work, most specific first.
_DATE_FIELDS = ("published-print", "published-online", "published", "issued")


def item_year(item: dict) -> int | None:
    """Year of a Crossref work from the first date field that has one."""
    for key in _DATE_FIELDS:
        parts = (item.get(key) or {}).get("date-parts") or [[]]
        if parts and parts[0] and parts[0][0] is not None:
            try:
                return int(parts[0][0])
            except (TypeError, ValueError):
                continue
    return None


def clean_text(s: str) -> str:
    """Strip markup tags, unescape HTML entities and collapse whitespace."""
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def format_paper(item: dict, compact: bool = False) -> str:
    """Format a Crossref work item into human-readable text."""
    title_list = item.get("title") or []
    title = clean_text(title_list[0] or "") if title_list else ""
    title = title or "Not available"
    authors = ", ".join(
        f"{a.get('given', '')} {a.get('family', '')}".strip() or "Unknown"
        for a in item.get("author", [])
    )
    year = item_year(item) or "Year unknown"
    doi = item.get("DOI", "Not available")
    venue_list = item.get("container-title") or []
    venue = venue_list[0] if venue_list else "Not available"
    citations = item.get("is-referenced-by-count", "Unknown")

    lines = [
        f"**{title}**",
        f"  Authors: {authors or 'Not available'}",
        f"  Year: {year}",
        f"  DOI: {doi}",
        f"  Venue: {venue}",
        f"  Citations: {citations}",
    ]
    if not compact:
        abstract = clean_text(item.get("abstract") or "") or "Not available"
        lines.append(f"  Abstract: {abstract}")
    lines.append("  [Source: Crossref]")
    return "\n".join(lines)


def normalize_doi(doi_input: str) -> str:
    """Extract bare DOI from various formats: URL, doi: prefix, bare."""
    doi = doi_input.strip()
    doi = re.sub(r"^https?://doi\.org/", "", doi)
    doi = re.sub(r"^doi:\s*", "", doi, flags=re.IGNORECASE)
    return doi


async def _call_api(url, params=None):
    """Call make_request, translate HTTP errors to custom exceptions.

    Sends a mailto param when a contact email is configured — this puts
    requests in Crossref's polite pool (better rate limits and reliability).
    """
    email = contact_email("CROSSREF_MAILTO")
    if email:
        if params is None:
            params = {}
        params["mailto"] = email
    try:
        return await make_request(url, params=params)
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 429:
            raise RateLimited("Crossref")
        raise SourceUnavailable("Crossref", f"HTTP {e.response.status_code}")


async def search(query: str, limit: int = 10, compact: bool = False) -> str:
    """Search Crossref for papers."""
    if not query.strip():
        raise SourceUnavailable("Crossref", "empty query")

    data = await _call_api(BASE_URL, params={"query": query, "rows": limit})

    if not data or "items" not in data.get("message", {}):
        raise SourceUnavailable("Crossref", "no results or unavailable")

    items = data["message"]["items"]
    if not items:
        raise SourceUnavailable("Crossref", "no results")

    results = [format_paper(item, compact=compact) for item in items]
    return "\n\n".join(results)


async def get_paper_details(doi: str) -> str:
    """Fetch detailed metadata for a paper by DOI from Crossref."""
    data = await _call_api(f"{BASE_URL}/{doi}")

    if not data or "message" not in data:
        raise SourceUnavailable("Crossref", f"no data for DOI '{doi}'")

    return format_paper(data["message"])


async def get_bibtex(doi_input: str) -> str:
    """Fetch BibTeX for a DOI via content negotiation with doi.org."""
    doi = normalize_doi(doi_input)
    if not doi:
        raise SourceUnavailable("Crossref", "empty DOI")

    url = f"https://doi.org/{doi}"
    try:
        bibtex = await make_request_text(url, accept="application/x-bibtex")
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 429:
            raise RateLimited("Crossref")
        raise SourceUnavailable("Crossref", f"HTTP {e.response.status_code}")

    if not bibtex:
        raise SourceUnavailable("Crossref", f"no BibTeX for DOI '{doi}'")

    return f"{bibtex.strip()}\n\n[Source: DOI content negotiation via doi.org]"


async def query_bibliographic(text: str, rows: int = 3) -> list[dict]:
    """Raw Crossref items for a bibliographic query (title + authors).

    Used by the local library's identity pipeline. Returns [] when Crossref
    has no candidates; raises SourceUnavailable on API failure.
    """
    if not text.strip():
        return []
    data = await _call_api(BASE_URL, params={"query.bibliographic": text, "rows": rows})
    if not data or "items" not in data.get("message", {}):
        raise SourceUnavailable("Crossref", "no data")
    return data["message"]["items"]
