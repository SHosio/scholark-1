from library.identify import find_doi_in_text, find_arxiv_id, arxiv_to_doi


def test_find_doi_plain():
    text = "Published in CHI. DOI: 10.1145/3411764.3445536 for reference."
    assert find_doi_in_text(text) == "10.1145/3411764.3445536"


def test_find_doi_in_url():
    text = "available at https://doi.org/10.1000/ABC.123,"
    assert find_doi_in_text(text) == "10.1000/abc.123"


def test_find_doi_strips_trailing_punctuation():
    assert find_doi_in_text("see 10.1234/xyz).") == "10.1234/xyz"


def test_find_doi_none():
    assert find_doi_in_text("no identifiers in this text at all") is None


def test_find_arxiv_id():
    assert find_arxiv_id("Preprint arXiv:2401.12345v2 [cs.HC]") == "2401.12345"


def test_find_arxiv_id_none():
    assert find_arxiv_id("nothing here") is None


def test_arxiv_to_doi():
    assert arxiv_to_doi("2401.12345") == "10.48550/arxiv.2401.12345"


def test_find_doi_glued_following_word():
    text = "https://doi.org/10.1145/3411764.3445536Permission to make digital"
    assert find_doi_in_text(text) == "10.1145/3411764.3445536"


def test_find_doi_glued_allcaps_run():
    assert find_doi_in_text("10.1145/3411764.3445536ACM ISBN 978-1") == "10.1145/3411764.3445536"


def test_find_doi_stops_at_comma():
    assert find_doi_in_text("DOI:10.1109/TVCG.2020.1234567,IEEE") == "10.1109/tvcg.2020.1234567"


def test_find_doi_legit_uppercase_suffix_kept():
    assert find_doi_in_text("see 10.1109/TVCG.2020.1234567 for details") == "10.1109/tvcg.2020.1234567"


import pytest
from unittest.mock import AsyncMock, patch
from library.identify import (
    guess_title, title_similarity, resolve_identity, SIMILARITY_THRESHOLD,
)


def test_guess_title_largest_font(make_pdf):
    path = make_pdf("titled.pdf", [[
        ("Journal of Testing, Vol 3", 9),
        ("A Grand Theory of Fixtures", 20),
        ("Alice Author and Bob Writer", 11),
    ]])
    assert guess_title(path) == "A Grand Theory of Fixtures"


def test_guess_title_textless_returns_none(make_pdf):
    assert guess_title(make_pdf("blank.pdf", [[]])) is None


def test_title_similarity():
    assert title_similarity("A Grand Theory of Fixtures", "a grand theory of fixtures!") > 0.95
    assert title_similarity("A Grand Theory of Fixtures", "Completely Different Work") < 0.5


@pytest.mark.asyncio
async def test_resolve_identity_doi_regex_wins(make_pdf):
    path = make_pdf("x.pdf", [[("t", 11)]])
    result = await resolve_identity(path, "text with DOI: 10.1145/12345.67890 inside")
    assert result["doi"] == "10.1145/12345.67890"
    assert result["status"] == "resolved"
    assert result["method"] == "doi-regex"


@pytest.mark.asyncio
async def test_resolve_identity_arxiv(make_pdf):
    path = make_pdf("x.pdf", [[("t", 11)]])
    result = await resolve_identity(path, "Preprint arXiv:2401.12345v1")
    assert result["doi"] == "10.48550/arxiv.2401.12345"
    assert result["method"] == "arxiv-id"


@pytest.mark.asyncio
async def test_resolve_identity_title_lookup_above_threshold(make_pdf):
    path = make_pdf("t.pdf", [[("A Grand Theory of Fixtures", 20), ("Alice Author", 11)]])
    with patch("library.identify.crossref.query_bibliographic", new_callable=AsyncMock) as q:
        q.return_value = [{"DOI": "10.1/Match", "title": ["A Grand Theory of Fixtures"],
                           "published-print": {"date-parts": [[2021]]}}]
        result = await resolve_identity(path, "no doi in this text")
    assert result["doi"] == "10.1/match"
    assert result["status"] == "resolved"
    assert result["method"] == "title-lookup"
    assert result["year"] == 2021


@pytest.mark.asyncio
async def test_resolve_identity_below_threshold_is_unresolved(make_pdf):
    path = make_pdf("t.pdf", [[("A Grand Theory of Fixtures", 20)]])
    with patch("library.identify.crossref.query_bibliographic", new_callable=AsyncMock) as q:
        q.return_value = [{"DOI": "10.1/wrong", "title": ["An Entirely Unrelated Paper"]}]
        result = await resolve_identity(path, "no doi here")
    assert result["doi"] is None
    assert result["status"] == "unresolved"


@pytest.mark.asyncio
async def test_resolve_identity_crossref_down_is_pending(make_pdf):
    from apis.errors import SourceUnavailable
    path = make_pdf("t.pdf", [[("A Grand Theory of Fixtures", 20)]])
    with patch("library.identify.crossref.query_bibliographic", new_callable=AsyncMock) as q:
        q.side_effect = SourceUnavailable("Crossref", "HTTP 503")
        result = await resolve_identity(path, "no doi here")
    assert result["status"] == "pending_resolution"


@pytest.mark.asyncio
async def test_resolve_identity_no_title_is_unresolved(make_pdf):
    path = make_pdf("blank.pdf", [[]])
    result = await resolve_identity(path, "")
    assert result["status"] == "unresolved"
    assert result["doi"] is None
