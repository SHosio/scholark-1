import pytest
from unittest.mock import AsyncMock, MagicMock, patch


def _mk_env(monkeypatch, tmp_path):
    monkeypatch.setenv("SCHOLARK_PDF_DIR", str(tmp_path))


@pytest.mark.asyncio
async def test_index_local_pdfs_no_folder_configured(monkeypatch):
    monkeypatch.delenv("SCHOLARK_PDF_DIR", raising=False)
    from server import index_local_pdfs
    result = await index_local_pdfs()
    assert "SCHOLARK_PDF_DIR" in result


@pytest.mark.asyncio
async def test_index_local_pdfs_formats_stats(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    stats = {"new": 3, "updated": 1, "unchanged": 5, "removed": 0,
             "skipped": ["scan.pdf"], "resolved": 3,
             "unresolved": ["mystery.pdf"], "pending": [],
             "retracted": [("bad.pdf", "10.9/retracted")]}
    with patch("server.index_folder", new_callable=AsyncMock) as idx, \
         patch("server._get_library") as lib:
        idx.return_value = stats
        from server import index_local_pdfs
        result = await index_local_pdfs()
    assert "3" in result
    assert "mystery.pdf" in result
    assert "RETRACTION ALERT" in result
    assert "10.9/retracted" in result
    assert "scan.pdf" in result


@pytest.mark.asyncio
async def test_search_local_pdfs_no_folder(monkeypatch):
    monkeypatch.delenv("SCHOLARK_PDF_DIR", raising=False)
    from server import search_local_pdfs
    result = await search_local_pdfs("anything")
    assert "SCHOLARK_PDF_DIR" in result


@pytest.mark.asyncio
async def test_search_local_pdfs_formats_results(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    rows = [
        {"doc_id": 1, "path": str(tmp_path / "smith2019.pdf"), "doi": "10.1/a",
         "title": "A Paper", "year": 2019, "status": "resolved", "page": 4,
         "text": "relevant chunk text about crowdsourcing", "score": 3.2},
        {"doc_id": 2, "path": str(tmp_path / "mystery.pdf"), "doi": None,
         "title": None, "year": None, "status": "unresolved", "page": 2,
         "text": "another chunk", "score": 1.1},
    ]
    with patch("server._get_library") as lib:
        lib.return_value.search_chunks.return_value = rows
        lib.return_value.chunk_count.return_value = 10
        from server import search_local_pdfs
        result = await search_local_pdfs("crowdsourcing")
    assert "smith2019.pdf" in result
    assert "p. 4" in result
    assert "10.1/a" in result
    assert "[Source: Local library" in result
    assert "unresolved identity" in result


@pytest.mark.asyncio
async def test_search_local_pdfs_empty_index_hints_indexing(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    with patch("server._get_library") as lib:
        lib.return_value.search_chunks.return_value = []
        lib.return_value.chunk_count.return_value = 0
        from server import search_local_pdfs
        result = await search_local_pdfs("anything")
    assert "index_local_pdfs" in result


@pytest.mark.asyncio
async def test_resolve_local_pdf_attaches_doi(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    doc = {"id": 1, "path": str(tmp_path / "mystery.pdf"), "hash": "h",
           "mtime": 1.0, "doi": None, "title": None, "year": None,
           "status": "unresolved"}
    with patch("server._get_library") as lib, \
         patch("apis.crossref.get_paper_details", new_callable=AsyncMock) as details, \
         patch("apis.openalex.is_retracted", new_callable=AsyncMock) as retr:
        lib.return_value.get_document_by_path.return_value = doc
        details.return_value = "**Found Paper**\n  Year: 2018\n  [Source: Crossref]"
        retr.return_value = False
        from server import resolve_local_pdf
        result = await resolve_local_pdf("mystery.pdf", "10.5555/found")
    lib.return_value.set_document_doi.assert_called_once()
    assert "10.5555/found" in result
    assert "Found Paper" in result


@pytest.mark.asyncio
async def test_resolve_local_pdf_unknown_file(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    with patch("server._get_library") as lib:
        lib.return_value.get_document_by_path.return_value = None
        from server import resolve_local_pdf
        result = await resolve_local_pdf("nope.pdf", "10.5555/x")
    assert "not in the index" in result.lower()


@pytest.mark.asyncio
async def test_resolve_local_pdf_bad_doi(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    from server import resolve_local_pdf
    result = await resolve_local_pdf("a.pdf", "not-a-doi")
    assert "valid DOI" in result


@pytest.mark.asyncio
async def test_resolve_local_pdf_retracted_paper_warns(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    doc = {"id": 1, "path": str(tmp_path / "m.pdf"), "hash": "h", "mtime": 1.0,
           "doi": None, "title": None, "year": None, "status": "unresolved"}
    with patch("server._get_library") as lib, \
         patch("apis.crossref.get_paper_details", new_callable=AsyncMock) as details, \
         patch("apis.openalex.is_retracted", new_callable=AsyncMock) as retr:
        lib.return_value.get_document_by_path.return_value = doc
        details.return_value = "**Bad Paper**\n  [Source: Crossref]"
        retr.return_value = True
        from server import resolve_local_pdf
        result = await resolve_local_pdf("m.pdf", "10.5555/bad")
    assert "RETRACTION ALERT" in result
