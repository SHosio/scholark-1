import pytest
import httpx
from unittest.mock import AsyncMock, patch
from apis.crossref import search, get_paper_details, get_bibtex, format_paper, normalize_doi
from apis.errors import SourceUnavailable


def _fake_crossref_item():
    return {
        "DOI": "10.1234/test.2021",
        "title": ["Spaced Repetition and Learning"],
        "author": [
            {"given": "Alice", "family": "Smith"},
            {"given": "Bob", "family": "Jones"},
        ],
        "published-print": {"date-parts": [[2021, 3]]},
        "container-title": ["CHI Conference"],
        "abstract": "We studied spaced repetition...",
        "is-referenced-by-count": 42,
    }


def test_normalize_doi_bare():
    assert normalize_doi("10.1234/test") == "10.1234/test"


def test_normalize_doi_url():
    assert normalize_doi("https://doi.org/10.1234/test") == "10.1234/test"


def test_normalize_doi_prefix():
    assert normalize_doi("doi: 10.1234/test") == "10.1234/test"


def test_normalize_doi_http_url():
    assert normalize_doi("http://doi.org/10.1234/test") == "10.1234/test"


def test_format_paper_includes_source():
    result = format_paper(_fake_crossref_item())
    assert "[Source: Crossref]" in result


def test_format_paper_includes_fields():
    result = format_paper(_fake_crossref_item())
    assert "Spaced Repetition and Learning" in result
    assert "Alice Smith" in result
    assert "2021" in result
    assert "10.1234/test.2021" in result


def test_format_paper_missing_fields():
    paper = {"DOI": "10.xxx/yyy"}
    result = format_paper(paper)
    assert "10.xxx/yyy" in result
    assert "Not available" in result


@pytest.mark.asyncio
async def test_search_returns_formatted():
    fake_resp = {"message": {"items": [_fake_crossref_item()]}}
    with patch("apis.crossref.make_request", new_callable=AsyncMock) as mock:
        mock.return_value = fake_resp
        result = await search("spaced repetition", limit=5)
        assert "Spaced Repetition" in result
        assert "[Source: Crossref]" in result


@pytest.mark.asyncio
async def test_search_failure_raises():
    with patch("apis.crossref.make_request", new_callable=AsyncMock) as mock:
        mock.return_value = None
        with pytest.raises(SourceUnavailable) as exc_info:
            await search("test")
        assert exc_info.value.source == "Crossref"


@pytest.mark.asyncio
async def test_get_bibtex_success():
    fake_bibtex = "@article{Smith2021,\n  title={Test},\n  author={Smith}\n}"
    with patch("apis.crossref.make_request_text", new_callable=AsyncMock) as mock:
        mock.return_value = fake_bibtex
        result = await get_bibtex("10.1234/test.2021")
        assert "@article" in result
        assert "[Source: DOI content negotiation via doi.org]" in result


@pytest.mark.asyncio
async def test_get_bibtex_failure_raises():
    with patch("apis.crossref.make_request_text", new_callable=AsyncMock) as mock:
        mock.return_value = None
        with pytest.raises(SourceUnavailable):
            await get_bibtex("10.1234/bad")


@pytest.mark.asyncio
async def test_search_sends_mailto_when_contact_email_set(monkeypatch):
    monkeypatch.setenv("SCHOLARK_CONTACT_EMAIL", "polite@example.com")
    fake_resp = {"message": {"items": [{"title": ["A Paper"], "DOI": "10.1/x"}]}}
    with patch("apis.crossref.make_request", new_callable=AsyncMock) as mock:
        mock.return_value = fake_resp
        await search("test query")
        params = mock.call_args.kwargs.get("params") or mock.call_args[1].get("params")
        assert params.get("mailto") == "polite@example.com"


@pytest.mark.asyncio
async def test_query_bibliographic_returns_items():
    with patch("apis.crossref.make_request", new_callable=AsyncMock) as mock:
        mock.return_value = {"message": {"items": [{"DOI": "10.1/a", "title": ["A Title"]}]}}
        from apis.crossref import query_bibliographic
        items = await query_bibliographic("A Title Smith")
        assert items[0]["DOI"] == "10.1/a"
        _, kwargs = mock.call_args
        assert kwargs["params"]["query.bibliographic"] == "A Title Smith"


@pytest.mark.asyncio
async def test_query_bibliographic_empty_on_no_items():
    with patch("apis.crossref.make_request", new_callable=AsyncMock) as mock:
        mock.return_value = {"message": {"items": []}}
        from apis.crossref import query_bibliographic
        assert await query_bibliographic("gibberish") == []
