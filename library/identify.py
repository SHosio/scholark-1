"""Identity resolution for local PDFs: map a file to a DOI without guessing."""

import re

_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:a-zA-Z0-9]+)")
_ARXIV_RE = re.compile(r"arXiv:\s*(\d{4}\.\d{4,5})(v\d+)?", re.IGNORECASE)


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
