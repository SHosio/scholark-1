"""PDF text extraction and chunking for the local library."""

import re

import pymupdf

# A bibliography is the densest keyword surface in a paper, so BM25 ranks it
# high while it carries no findings. Roughly a quarter of an HCI paper's chunks
# sit after the heading. Density rules misfire here because HCI body prose cites
# heavily, so position is the discriminator.
_REFERENCE_HEADING = re.compile(r"\bREFERENCES\b|\bReferences\b")
# Codebooks and interview guides follow the bibliography in about a fifth of
# papers. That material is worth searching, so the cut stops when it starts.
_APPENDIX_HEADING = re.compile(
    r"\bAPPENDI(?:X|CES)\b|\bAppendix\b|\bSupplementary Materials?\b"
)
# Below this, the prose left before the heading is an acknowledgment fragment
# rather than a passage worth indexing.
MIN_PREFIX_WORDS = 20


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


def reference_span(texts: list[str]) -> tuple[int, int] | None:
    """Index range of the bibliography, as (start, end) with end exclusive.

    Anchors on the last heading match, so prose that mentions "References"
    cuts less rather than more. Returns None when no heading is found or when
    the span would swallow the whole document.
    """
    heads = [i for i, t in enumerate(texts) if _REFERENCE_HEADING.search(t)]
    if not heads:
        return None
    start = heads[-1]
    if start == 0:
        return None
    end = len(texts)
    for i in range(start + 1, len(texts)):
        if _APPENDIX_HEADING.search(texts[i]):
            end = i
            break
    return (start, end)


def text_before_reference_heading(text: str) -> str:
    """The part of a chunk that comes before the bibliography starts."""
    match = None
    for match in _REFERENCE_HEADING.finditer(text):
        pass
    return text[: match.start()].strip() if match else text


def strip_reference_tail(
    chunks: list[tuple[int, str]]
) -> list[tuple[int, str]]:
    """Drop the bibliography chunks, keeping any appendix that follows it.

    The heading chunk is a 200-word window, so it usually opens with the tail
    of the conclusion. That prose is truncated at the heading and kept, unless
    too little of it remains to be worth a chunk.
    """
    span = reference_span([text for _page, text in chunks])
    if span is None:
        return chunks
    start, end = span
    page, text = chunks[start]
    prefix = text_before_reference_heading(text)
    head = [(page, prefix)] if len(prefix.split()) >= MIN_PREFIX_WORDS else []
    return chunks[:start] + head + chunks[end:]
