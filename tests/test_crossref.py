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


# --- years from every date field, clean titles ---

from apis import crossref


def test_item_year_falls_back_to_issued():
    assert crossref.item_year({"issued": {"date-parts": [[2024, 5]]}}) == 2024


def test_item_year_prefers_print_then_online_then_published():
    item = {
        "published-print": {"date-parts": [[2020]]},
        "published-online": {"date-parts": [[2019]]},
        "published": {"date-parts": [[2018]]},
        "issued": {"date-parts": [[2017]]},
    }
    assert crossref.item_year(item) == 2020
    del item["published-print"]
    assert crossref.item_year(item) == 2019
    del item["published-online"]
    assert crossref.item_year(item) == 2018


def test_item_year_none_when_no_dates():
    assert crossref.item_year({}) is None
    assert crossref.item_year({"issued": {"date-parts": [[None]]}}) is None


def test_clean_text_strips_tags_entities_and_whitespace():
    assert crossref.clean_text("  <jats:p>Trust &amp;\n  <i>AI</i></jats:p> ") == "Trust & AI"


def test_format_paper_cleans_title_and_uses_issued_year():
    out = crossref.format_paper({"title": ["Trust &amp; <i>AI</i>"], "DOI": "10.1/x",
                                 "issued": {"date-parts": [[2023]]}})
    assert "**Trust & AI**" in out and "Year: 2023" in out


def test_format_paper_cleans_abstract():
    out = crossref.format_paper({"title": ["T"], "abstract": "<jats:p>A &lt; B</jats:p>"})
    assert "  Abstract: A < B" in out
