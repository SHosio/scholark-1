"""PDF text extraction and chunking for the local library."""

import pymupdf


class ExtractionError(Exception):
    """PDF could not be opened or read (corrupt, encrypted, not a PDF)."""


def extract_pages(pdf_path: str) -> list[str]:
    """Extract text per page. Empty string for pages without a text layer."""
    try:
        doc = pymupdf.open(pdf_path)
        if doc.needs_pass:
            doc.close()
            raise ExtractionError(f"encrypted PDF: {pdf_path}")
        pages = [page.get_text() for page in doc]
        doc.close()
        return pages
    except ExtractionError:
        raise
    except Exception as e:
        raise ExtractionError(f"cannot read {pdf_path}: {e}") from e


def chunk_pages(
    pages: list[str], chunk_words: int = 200, overlap_words: int = 50
) -> list[tuple[int, str]]:
    """Split page texts into overlapping word windows.

    Returns (page_number_1based, chunk_text) tuples. A chunk's page is the
    page its first word appears on.
    """
    words: list[tuple[str, int]] = []
    for page_no, text in enumerate(pages, start=1):
        for w in text.split():
            words.append((w, page_no))
    if not words:
        return []

    chunks = []
    step = chunk_words - overlap_words
    start = 0
    while start < len(words):
        window = words[start : start + chunk_words]
        chunks.append((window[0][1], " ".join(w for w, _ in window)))
        if start + chunk_words >= len(words):
            break
        start += step
    return chunks
