import pytest
from library.extract import (
    ExtractionError,
    chunk_pages,
    extract_pages,
    reference_span,
    strip_reference_tail,
)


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


def test_reference_span_covers_tail():
    texts = ["body one", "body two", "REFERENCES [1] Someone. 2020.", "[2] Other. 2021."]
    assert reference_span(texts) == (2, 4)


def test_reference_span_none_without_heading():
    assert reference_span(["body one", "body two"]) is None


def test_reference_span_empty_input():
    assert reference_span([]) is None


def test_reference_span_uses_last_heading():
    """Prose mentioning references must not cut the paper in half."""
    texts = [
        "we grouped References to prior work by year",
        "more body text",
        "REFERENCES [1] Someone. 2020.",
    ]
    assert reference_span(texts) == (2, 3)


def test_reference_span_stops_at_appendix():
    """Codebooks and interview guides sit after the bibliography and must survive."""
    texts = [
        "body",
        "REFERENCES [1] Someone. 2020.",
        "[2] Other. 2021.",
        "APPENDIX A: full codebook",
        "code definitions continue",
    ]
    assert reference_span(texts) == (1, 3)


def test_reference_span_appendix_before_references_is_ignored():
    texts = [
        "Appendix mentioned early in the body",
        "REFERENCES [1] Someone. 2020.",
        "[2] Other. 2021.",
    ]
    assert reference_span(texts) == (1, 3)


def test_strip_reference_tail_keeps_prose_before_the_heading():
    """The heading chunk opens with the tail of the conclusion; that must survive."""
    prose = " ".join(f"w{i}" for i in range(40))
    chunks = [(1, "body"), (9, f"{prose} References [1] A. 2020."), (9, "[2] B. 2021.")]
    kept = strip_reference_tail(chunks)
    assert kept == [(1, "body"), (9, prose)]


def test_strip_reference_tail_drops_a_stub_prefix():
    """A few stray words before the heading are not worth a chunk."""
    chunks = [(1, "body"), (9, "thanks all References [1] A. 2020.")]
    assert strip_reference_tail(chunks) == [(1, "body")]


def test_strip_reference_tail_drops_span():
    chunks = [(1, "body"), (9, "REFERENCES [1] A. 2020."), (9, "[2] B. 2021.")]
    assert strip_reference_tail(chunks) == [(1, "body")]


def test_strip_reference_tail_keeps_appendix():
    chunks = [
        (1, "body"),
        (8, "REFERENCES [1] A. 2020."),
        (9, "APPENDIX A: codebook"),
    ]
    assert strip_reference_tail(chunks) == [(1, "body"), (9, "APPENDIX A: codebook")]


def test_strip_reference_tail_unchanged_without_heading():
    chunks = [(1, "body one"), (2, "body two")]
    assert strip_reference_tail(chunks) == chunks


def test_strip_reference_tail_never_empties_a_document():
    """A paper that is all bibliography by our rule keeps its text rather than vanishing."""
    chunks = [(1, "REFERENCES [1] A. 2020."), (1, "[2] B. 2021.")]
    assert strip_reference_tail(chunks) == chunks
