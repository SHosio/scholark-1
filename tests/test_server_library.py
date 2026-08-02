import os
import pytest
from unittest.mock import AsyncMock, MagicMock, patch


def _mk_env(monkeypatch, tmp_path):
    monkeypatch.setenv("SCHOLARK_PDF_DIR", str(tmp_path))


_ZERO_STATS = {"new": 0, "updated": 0, "unchanged": 0, "removed": 0, "skipped": [],
               "resolved": 0, "unresolved": [], "pending": [], "retracted": []}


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
    with patch("server.index_folder", new_callable=AsyncMock) as idx, \
         patch("server._get_library") as lib:
        idx.return_value = dict(_ZERO_STATS)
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
async def test_search_local_pdfs_empty_folder_message(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    with patch("server.index_folder", new_callable=AsyncMock) as idx, \
         patch("server._get_library") as lib:
        idx.return_value = dict(_ZERO_STATS)
        lib.return_value.search_chunks.return_value = []
        lib.return_value.chunk_count.return_value = 0
        from server import search_local_pdfs
        result = await search_local_pdfs("anything")
    assert "No searchable PDFs in the index" in result
    assert str(tmp_path) in result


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
        lib.return_value.find_documents_by_basename.return_value = []
        from server import resolve_local_pdf
        result = await resolve_local_pdf("nope.pdf", "10.5555/x")
    assert "not in the index" in result.lower()


@pytest.mark.asyncio
async def test_resolve_local_pdf_basename_fallback(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    doc = {"id": 1, "path": str(tmp_path / "sub" / "mystery.pdf"), "hash": "h",
           "mtime": 1.0, "doi": None, "title": None, "year": None,
           "status": "unresolved"}
    with patch("server._get_library") as lib, \
         patch("apis.crossref.get_paper_details", new_callable=AsyncMock) as details, \
         patch("apis.openalex.is_retracted", new_callable=AsyncMock) as retr:
        lib.return_value.get_document_by_path.return_value = None
        lib.return_value.find_documents_by_basename.return_value = [doc]
        details.return_value = "**Found Paper**\n  Year: 2018\n  [Source: Crossref]"
        retr.return_value = False
        from server import resolve_local_pdf
        result = await resolve_local_pdf("mystery.pdf", "10.5555/found")
    lib.return_value.find_documents_by_basename.assert_called_once_with("mystery.pdf")
    lib.return_value.set_document_doi.assert_called_once_with(
        doc["path"], "10.5555/found", "Found Paper", 2018
    )
    assert "10.5555/found" in result


@pytest.mark.asyncio
async def test_resolve_local_pdf_basename_ambiguous(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    doc_a = {"id": 1, "path": str(tmp_path / "a" / "mystery.pdf"), "hash": "h",
             "mtime": 1.0, "doi": None, "title": None, "year": None,
             "status": "unresolved"}
    doc_b = {"id": 2, "path": str(tmp_path / "b" / "mystery.pdf"), "hash": "h",
             "mtime": 1.0, "doi": None, "title": None, "year": None,
             "status": "unresolved"}
    with patch("server._get_library") as lib:
        lib.return_value.get_document_by_path.return_value = None
        lib.return_value.find_documents_by_basename.return_value = [doc_a, doc_b]
        from server import resolve_local_pdf
        result = await resolve_local_pdf("mystery.pdf", "10.5555/found")
    assert os.path.join("a", "mystery.pdf") in result
    assert os.path.join("b", "mystery.pdf") in result
    lib.return_value.set_document_doi.assert_not_called()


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


@pytest.mark.asyncio
async def test_fetch_paper_details_shows_local_copy(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    doc = {"id": 1, "path": str(tmp_path / "smith2019.pdf"), "hash": "h",
           "mtime": 1.0, "doi": "10.1234/test", "title": "T", "year": 2019,
           "status": "resolved"}
    with patch("apis.semantic_scholar.get_paper_details", new_callable=AsyncMock) as ss, \
         patch("apis.openalex.is_retracted", new_callable=AsyncMock) as retr, \
         patch("server._get_cache") as cache, \
         patch("server._get_library") as lib, \
         patch("server._library_in_use", return_value=True):
        cache.return_value.get.return_value = None
        ss.return_value = "**Test Paper**\n  [Source: Semantic Scholar]"
        retr.return_value = False
        lib.return_value.get_document_by_doi.return_value = doc
        from server import fetch_paper_details
        result = await fetch_paper_details("10.1234/test")
    assert "full text on this machine" in result
    assert "smith2019.pdf" in result


@pytest.mark.asyncio
async def test_fetch_paper_details_no_local_note_when_absent(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    with patch("apis.semantic_scholar.get_paper_details", new_callable=AsyncMock) as ss, \
         patch("apis.openalex.is_retracted", new_callable=AsyncMock) as retr, \
         patch("server._get_cache") as cache, \
         patch("server._get_library") as lib:
        cache.return_value.get.return_value = None
        ss.return_value = "**Test Paper**\n  [Source: Semantic Scholar]"
        retr.return_value = False
        lib.return_value.get_document_by_doi.return_value = None
        from server import fetch_paper_details
        result = await fetch_paper_details("10.1234/test")
    assert "full text on this machine" not in result


@pytest.mark.asyncio
async def test_search_papers_lists_local_copies(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    doc = {"id": 1, "path": str(tmp_path / "here.pdf"), "hash": "h",
           "mtime": 1.0, "doi": "10.1000/ss", "title": "T", "year": 2019,
           "status": "resolved"}

    def by_doi(doi):
        return doc if doi == "10.1000/ss" else None

    with patch("apis.semantic_scholar.search", new_callable=AsyncMock) as ss, \
         patch("apis.openalex.search", new_callable=AsyncMock) as oa, \
         patch("apis.crossref.search", new_callable=AsyncMock) as cr, \
         patch("apis.pubmed.search", new_callable=AsyncMock) as pm, \
         patch("server._get_library") as lib, \
         patch("server._library_in_use", return_value=True):
        ss.return_value = "**Paper A**\n  DOI: 10.1000/ss\n  [Source: Semantic Scholar]"
        oa.return_value = "**Paper B**\n  DOI: 10.1000/oa\n  [Source: OpenAlex]"
        cr.return_value = "**Paper C**\n  DOI: 10.1000/cr\n  [Source: Crossref]"
        pm.return_value = "**Paper D**\n  DOI: 10.1000/pm\n  [Source: Europe PMC]"
        lib.return_value.get_document_by_doi.side_effect = by_doi
        from server import search_papers
        result = await search_papers("test query")
    assert "full text on this machine" in result
    assert "here.pdf" in result
    assert "10.1000/ss" in result


@pytest.mark.asyncio
async def test_local_copy_note_survives_library_errors(monkeypatch):
    monkeypatch.delenv("SCHOLARK_PDF_DIR", raising=False)
    import server
    with patch("server._get_library", side_effect=Exception("boom")):
        # Indicators must never break the primary tool result
        assert server._local_copy_note(["10.1/x"]) == ""


@pytest.mark.asyncio
async def test_search_local_pdfs_advertises_semantic_when_off(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    rows = [{"doc_id": 1, "path": str(tmp_path / "a.pdf"), "doi": "10.1/a",
             "title": "T", "year": 2020, "status": "resolved", "page": 1,
             "text": "chunk", "score": 1.0, "chunk_id": 1}]
    with patch("server.index_folder", new_callable=AsyncMock) as idx, \
         patch("server._get_library") as lib, \
         patch("server.lib_semantic.semantic_available", return_value=False):
        idx.return_value = dict(_ZERO_STATS)
        lib.return_value.search_chunks.return_value = rows
        lib.return_value.chunk_count.return_value = 5
        from server import search_local_pdfs
        result = await search_local_pdfs("chunk")
    assert "enable_semantic_search" in result


@pytest.mark.asyncio
async def test_enable_semantic_search_installs_and_embeds(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    with patch("server.lib_semantic.semantic_available", return_value=False), \
         patch("server.lib_semantic.install_fastembed", return_value=(True, "installed")), \
         patch("server.lib_semantic.embed_texts", side_effect=lambda ts: [[0.1] * 4 for _ in ts]), \
         patch("server._get_library") as lib:
        lib.return_value.chunks_missing_vectors.return_value = [(1, "aaa"), (2, "bbb")]
        lib.return_value.chunk_count.return_value = 2
        from server import enable_semantic_search
        result = await enable_semantic_search()
    assert "2" in result
    assert lib.return_value.store_vector.call_count == 2


@pytest.mark.asyncio
async def test_enable_semantic_search_embeds_only_missing(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    with patch("server.lib_semantic.semantic_available", return_value=True), \
         patch("server.lib_semantic.embed_texts", side_effect=lambda ts: [[0.1] * 4 for _ in ts]), \
         patch("server._get_library") as lib:
        lib.return_value.chunks_missing_vectors.return_value = [(2, "bbb")]
        lib.return_value.chunk_count.return_value = 2
        from server import enable_semantic_search
        result = await enable_semantic_search()
    lib.return_value.store_vector.assert_called_once_with(2, [0.1] * 4)
    assert "1" in result


@pytest.mark.asyncio
async def test_search_auto_indexes_before_searching(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    rows = [{"doc_id": 1, "path": str(tmp_path / "a.pdf"), "doi": "10.1/a",
             "title": "T", "year": 2020, "status": "resolved", "page": 1,
             "text": "chunk", "score": 1.0, "chunk_id": 1}]
    stats = {**_ZERO_STATS, "new": 3, "removed": 1, "unresolved": ["m.pdf"]}
    with patch("server.index_folder", new_callable=AsyncMock) as idx, \
         patch("server._get_library") as lib:
        idx.return_value = stats
        lib.return_value.search_chunks.return_value = rows
        lib.return_value.chunk_count.return_value = 5
        from server import search_local_pdfs
        result = await search_local_pdfs("chunk")
    idx.assert_awaited_once()
    assert "Auto-indexed first: 3 new, 0 updated, 1 removed" in result
    assert "m.pdf" in result


@pytest.mark.asyncio
async def test_search_silent_when_unchanged(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    rows = [{"doc_id": 1, "path": str(tmp_path / "a.pdf"), "doi": "10.1/a",
             "title": "T", "year": 2020, "status": "resolved", "page": 1,
             "text": "chunk", "score": 1.0, "chunk_id": 1}]
    with patch("server.index_folder", new_callable=AsyncMock) as idx, \
         patch("server._get_library") as lib:
        idx.return_value = dict(_ZERO_STATS)
        lib.return_value.search_chunks.return_value = rows
        lib.return_value.chunk_count.return_value = 5
        from server import search_local_pdfs
        result = await search_local_pdfs("chunk")
    assert "Auto-indexed" not in result


@pytest.mark.asyncio
async def test_search_surfaces_retraction_from_auto_run(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    rows = [{"doc_id": 1, "path": str(tmp_path / "a.pdf"), "doi": "10.1/a",
             "title": "T", "year": 2020, "status": "resolved", "page": 1,
             "text": "chunk", "score": 1.0, "chunk_id": 1}]
    stats = {**_ZERO_STATS, "new": 1, "retracted": [("bad.pdf", "10.5555/bad")]}
    with patch("server.index_folder", new_callable=AsyncMock) as idx, \
         patch("server._get_library") as lib:
        idx.return_value = stats
        lib.return_value.search_chunks.return_value = rows
        lib.return_value.chunk_count.return_value = 5
        from server import search_local_pdfs
        result = await search_local_pdfs("chunk")
    assert "RETRACTION ALERT" in result
    assert "10.5555/bad" in result


@pytest.mark.asyncio
async def test_search_retraction_alert_survives_zero_churn(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    rows = [{"doc_id": 1, "path": str(tmp_path / "a.pdf"), "doi": "10.1/a",
             "title": "T", "year": 2020, "status": "resolved", "page": 1,
             "text": "chunk", "score": 1.0, "chunk_id": 1}]
    stats = {**_ZERO_STATS, "retracted": [("bad.pdf", "10.5555/bad")]}
    with patch("server.index_folder", new_callable=AsyncMock) as idx, \
         patch("server._get_library") as lib:
        idx.return_value = stats
        lib.return_value.search_chunks.return_value = rows
        lib.return_value.chunk_count.return_value = 5
        from server import search_local_pdfs
        result = await search_local_pdfs("chunk")
    assert "RETRACTION ALERT" in result
    assert "10.5555/bad" in result
    assert "Auto-indexed" not in result


@pytest.mark.asyncio
async def test_search_retraction_alert_survives_no_matches(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    stats = {**_ZERO_STATS, "retracted": [("bad.pdf", "10.5555/bad")]}
    with patch("server.index_folder", new_callable=AsyncMock) as idx, \
         patch("server._get_library") as lib:
        idx.return_value = stats
        lib.return_value.search_chunks.return_value = []
        lib.return_value.chunk_count.return_value = 5
        from server import search_local_pdfs
        result = await search_local_pdfs("nonsense query")
    assert "RETRACTION ALERT" in result
    assert "10.5555/bad" in result
    assert "No local matches" in result


@pytest.mark.asyncio
async def test_search_survives_auto_index_failure(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    rows = [{"doc_id": 1, "path": str(tmp_path / "a.pdf"), "doi": "10.1/a",
             "title": "T", "year": 2020, "status": "resolved", "page": 1,
             "text": "chunk", "score": 1.0, "chunk_id": 1}]
    with patch("server.index_folder", new_callable=AsyncMock) as idx, \
         patch("server._get_library") as lib:
        idx.side_effect = RuntimeError("disk exploded")
        lib.return_value.search_chunks.return_value = rows
        lib.return_value.chunk_count.return_value = 5
        from server import search_local_pdfs
        result = await search_local_pdfs("chunk")
    assert "Auto-index failed" in result
    assert "chunk" in result


@pytest.mark.asyncio
async def test_search_auto_embeds_missing_vectors_when_semantic_on(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    rows = [{"doc_id": 1, "path": str(tmp_path / "a.pdf"), "doi": "10.1/a",
             "title": "T", "year": 2020, "status": "resolved", "page": 1,
             "text": "chunk", "score": 1.0, "chunk_id": 1}]
    with patch("server.index_folder", new_callable=AsyncMock) as idx, \
         patch("server._get_library") as lib, \
         patch("server.lib_semantic.semantic_available", return_value=True), \
         patch("server.lib_semantic.hybrid_rerank", side_effect=lambda r, q, d, limit: r[:limit]), \
         patch("server._embed_missing_chunks") as embed:
        idx.return_value = {**_ZERO_STATS, "new": 1}
        lib.return_value.search_chunks.return_value = rows
        lib.return_value.chunk_count.return_value = 5
        lib.return_value.vector_count.return_value = 4
        from server import search_local_pdfs
        await search_local_pdfs("chunk")
    embed.assert_called_once()


@pytest.mark.asyncio
async def test_search_auto_embeds_even_when_index_was_empty_at_activation(monkeypatch, tmp_path):
    """enable_semantic_search on an empty index leaves vector_count() at 0
    forever; auto-embed must still self-activate on the next search once
    chunks exist, so the gate must not require vector_count() > 0."""
    _mk_env(monkeypatch, tmp_path)
    rows = [{"doc_id": 1, "path": str(tmp_path / "a.pdf"), "doi": "10.1/a",
             "title": "T", "year": 2020, "status": "resolved", "page": 1,
             "text": "chunk", "score": 1.0, "chunk_id": 1}]
    with patch("server.index_folder", new_callable=AsyncMock) as idx, \
         patch("server._get_library") as lib, \
         patch("server.lib_semantic.semantic_available", return_value=True), \
         patch("server.lib_semantic.hybrid_rerank", side_effect=lambda r, q, d, limit: r[:limit]), \
         patch("server._embed_missing_chunks") as embed:
        idx.return_value = {**_ZERO_STATS, "new": 1}
        lib.return_value.search_chunks.return_value = rows
        lib.return_value.chunk_count.return_value = 5
        lib.return_value.vector_count.return_value = 0
        from server import search_local_pdfs
        await search_local_pdfs("chunk")
    embed.assert_called_once()


@pytest.mark.asyncio
async def test_search_labels_embed_failure_distinctly_from_index_failure(monkeypatch, tmp_path):
    _mk_env(monkeypatch, tmp_path)
    rows = [{"doc_id": 1, "path": str(tmp_path / "a.pdf"), "doi": "10.1/a",
             "title": "T", "year": 2020, "status": "resolved", "page": 1,
             "text": "chunk", "score": 1.0, "chunk_id": 1}]
    with patch("server.index_folder", new_callable=AsyncMock) as idx, \
         patch("server._get_library") as lib, \
         patch("server.lib_semantic.semantic_available", return_value=True), \
         patch("server.lib_semantic.hybrid_rerank", side_effect=lambda r, q, d, limit: r[:limit]), \
         patch("server._embed_missing_chunks", side_effect=RuntimeError("gpu on fire")):
        idx.return_value = dict(_ZERO_STATS)
        lib.return_value.search_chunks.return_value = rows
        lib.return_value.chunk_count.return_value = 5
        lib.return_value.vector_count.return_value = 4
        from server import search_local_pdfs
        result = await search_local_pdfs("chunk")
    assert "Auto-embed failed" in result
    assert "gpu on fire" in result
    assert "Auto-index failed" not in result
    assert "chunk" in result
