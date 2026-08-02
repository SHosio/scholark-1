import pytest
from library.extract import extract_pages, chunk_pages, ExtractionError


def test_extract_pages_returns_text_per_page(make_pdf):
    path = make_pdf("two.pdf", [
        [("hello page one", 11)],
        [("hello page two", 11)],
    ])
    pages = extract_pages(path)
    assert len(pages) == 2
    assert "page one" in pages[0]
    assert "page two" in pages[1]


def test_extract_pages_textless_page_is_empty_string(make_pdf):
    path = make_pdf("blank.pdf", [[]])
    pages = extract_pages(path)
    assert len(pages) == 1
    assert pages[0].strip() == ""


def test_extract_pages_unreadable_raises(tmp_path):
    bad = tmp_path / "corrupt.pdf"
    bad.write_bytes(b"this is not a pdf at all")
    with pytest.raises(ExtractionError):
        extract_pages(str(bad))


def test_chunk_pages_windows_and_overlap():
    words_p1 = " ".join(f"w{i}" for i in range(250))
    chunks = chunk_pages([words_p1], chunk_words=200, overlap_words=50)
    assert len(chunks) == 2
    assert chunks[0][0] == 1
    assert chunks[0][1].split()[0] == "w0"
    # Second chunk starts at word 150 (200 - 50 overlap)
    assert chunks[1][1].split()[0] == "w150"


def test_chunk_pages_page_attribution():
    p1 = " ".join(f"a{i}" for i in range(180))
    p2 = " ".join(f"b{i}" for i in range(200))
    chunks = chunk_pages([p1, p2], chunk_words=200, overlap_words=50)
    # First chunk starts on page 1; a later chunk starts within page 2's words
    assert chunks[0][0] == 1
    assert chunks[-1][0] == 2


def test_chunk_pages_no_redundant_tail_chunk():
    """Regression test: 180-word doc must produce exactly 1 chunk, not a redundant tail."""
    words = " ".join(f"w{i}" for i in range(180))
    chunks = chunk_pages([words], chunk_words=200, overlap_words=50)
    assert len(chunks) == 1


def test_chunk_pages_short_doc_single_chunk():
    chunks = chunk_pages(["just a few words here"], chunk_words=200, overlap_words=50)
    assert len(chunks) == 1
    assert chunks[0] == (1, "just a few words here")


def test_chunk_pages_empty_doc():
    assert chunk_pages([""]) == []
