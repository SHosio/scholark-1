"""Identity resolution for local PDFs: map a file to a DOI without guessing."""

import re
from difflib import SequenceMatcher

import pymupdf

from apis import crossref
from apis.errors import SourceUnavailable

_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:a-zA-Z0-9]+)")
_ARXIV_RE = re.compile(r"arXiv:\s*(\d{4}\.\d{4,5})(v\d+)?", re.IGNORECASE)

SIMILARITY_THRESHOLD = 0.9


def find_doi_in_text(text: str) -> str | None:
    match = _DOI_RE.search(text)
    if not match:
        return None
    doi = match.group(1).rstrip(".,;:)]}")
    # PDF text extraction often glues a following word onto the DOI with no
    # separator (e.g. "...3445536Permission to make"). A capitalized word or
    # all-caps run directly after a digit is never part of a real DOI suffix.
    doi = re.sub(r"(?<=\d)(?:[A-Z][a-z]+|[A-Z]{2,})$", "", doi)
    return doi.rstrip(".,;:)]}").lower()


def find_arxiv_id(text: str) -> str | None:
    match = _ARXIV_RE.search(text)
    return match.group(1) if match else None


def arxiv_to_doi(arxiv_id: str) -> str:
    return f"10.48550/arxiv.{arxiv_id}"


def guess_title(pdf_path: str) -> str | None:
    """Largest-font text spans on page 1, joined. Heuristic, may be wrong;
    resolve_identity only trusts it when Crossref confirms above threshold."""
    try:
        doc = pymupdf.open(pdf_path)
    except Exception:
        return None
    if doc.page_count == 0:
        doc.close()
        return None
    spans = []
    for block in doc[0].get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span["text"].strip()
                if len(text) >= 4:
                    spans.append((span["size"], text))
    doc.close()
    if not spans:
        return None
    max_size = max(size for size, _ in spans)
    title = " ".join(text for size, text in spans if size >= max_size - 0.5)
    return title[:300] if title else None


def _normalize(s: str) -> str:
    return "".join(c.lower() if c.isalnum() else " " for c in s).strip()


def title_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, _normalize(a), _normalize(b)).ratio()


def _item_year(item: dict) -> int | None:
    for key in ("published-print", "published-online", "issued"):
        parts = item.get(key, {}).get("date-parts", [[]])
        if parts and parts[0]:
            return parts[0][0]
    return None


async def resolve_identity(pdf_path: str, first_pages_text: str) -> dict:
    """Resolve a PDF to a DOI. Never guesses: below-threshold title matches
    come back unresolved."""
    unresolved = {"doi": None, "title": None, "year": None,
                  "status": "unresolved", "method": None}

    doi = find_doi_in_text(first_pages_text)
    if doi:
        return {"doi": doi, "title": None, "year": None,
                "status": "resolved", "method": "doi-regex"}

    arxiv = find_arxiv_id(first_pages_text)
    if arxiv:
        return {"doi": arxiv_to_doi(arxiv), "title": None, "year": None,
                "status": "resolved", "method": "arxiv-id"}

    title = guess_title(pdf_path)
    if not title:
        return unresolved

    try:
        items = await crossref.query_bibliographic(title)
    except SourceUnavailable:
        return {**unresolved, "title": title, "status": "pending_resolution"}

    for item in items:
        candidate = (item.get("title") or [""])[0]
        if candidate and title_similarity(title, candidate) >= SIMILARITY_THRESHOLD:
            return {"doi": item["DOI"].lower(), "title": candidate,
                    "year": _item_year(item), "status": "resolved",
                    "method": "title-lookup"}

    return {**unresolved, "title": title}
