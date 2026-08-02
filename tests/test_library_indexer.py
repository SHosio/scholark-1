import os
import pytest
from unittest.mock import AsyncMock, patch
from library.db import LibraryDB
from library.indexer import index_folder, file_hash


@pytest.fixture
def db(tmp_path):
    return LibraryDB(db_path=str(tmp_path / "library.db"))


def _pdf_with_doi(make_pdf, name="a.pdf", doi="10.1145/111.222"):
    return make_pdf(name, [[(f"Some Paper Title", 20), (f"DOI: {doi}", 10),
                            ("Lots of body text " * 30, 10)]])


@pytest.mark.asyncio
async def test_index_new_pdf_resolves_and_chunks(db, make_pdf, tmp_path):
    _pdf_with_doi(make_pdf)
    with patch("library.indexer.openalex.is_retracted", new_callable=AsyncMock) as retr:
        retr.return_value = False
        stats = await index_folder(str(tmp_path), db)
    assert stats["new"] == 1
    assert stats["resolved"] == 1
    doc = db.get_document_by_doi("10.1145/111.222")
    assert doc is not None
    assert doc["status"] == "resolved"
    assert db.chunk_count() >= 1


@pytest.mark.asyncio
async def test_index_unchanged_file_skipped(db, make_pdf, tmp_path):
    _pdf_with_doi(make_pdf)
    with patch("library.indexer.openalex.is_retracted", new_callable=AsyncMock) as retr:
        retr.return_value = False
        await index_folder(str(tmp_path), db)
        stats = await index_folder(str(tmp_path), db)
    assert stats["unchanged"] == 1
    assert stats["new"] == 0


@pytest.mark.asyncio
async def test_index_removes_deleted_files(db, make_pdf, tmp_path):
    path = _pdf_with_doi(make_pdf)
    with patch("library.indexer.openalex.is_retracted", new_callable=AsyncMock) as retr:
        retr.return_value = False
        await index_folder(str(tmp_path), db)
        os.remove(path)
        stats = await index_folder(str(tmp_path), db)
    assert stats["removed"] == 1
    assert db.stats()["total"] == 0
    assert db.search_chunks("body") == []


@pytest.mark.asyncio
async def test_index_textless_pdf_skipped(db, make_pdf, tmp_path):
    make_pdf("scan.pdf", [[]])
    stats = await index_folder(str(tmp_path), db)
    assert stats["skipped"] == ["scan.pdf"]
    assert db.get_document_by_path(str(tmp_path / "scan.pdf"))["status"] == "skipped"


@pytest.mark.asyncio
async def test_index_reports_retracted(db, make_pdf, tmp_path):
    _pdf_with_doi(make_pdf, doi="10.9999/retracted")
    with patch("library.indexer.openalex.is_retracted", new_callable=AsyncMock) as retr:
        retr.return_value = True
        stats = await index_folder(str(tmp_path), db)
    assert stats["retracted"] == [("a.pdf", "10.9999/retracted")]


@pytest.mark.asyncio
async def test_index_unresolved_pdf_still_searchable(db, make_pdf, tmp_path):
    make_pdf("mystery.pdf", [[("Untitled Scribbles", 20),
                              ("findable quokka content " * 20, 10)]])
    with patch("library.identify.crossref.query_bibliographic", new_callable=AsyncMock) as q:
        q.return_value = []
        stats = await index_folder(str(tmp_path), db)
    assert stats["unresolved"] == ["mystery.pdf"]
    results = db.search_chunks("quokka")
    assert len(results) >= 1
    assert results[0]["status"] == "unresolved"


@pytest.mark.asyncio
async def test_index_unresolved_pdf_in_subfolder_reports_relative_path(db, make_pdf, tmp_path):
    os.makedirs(str(tmp_path / "sub"), exist_ok=True)
    make_pdf("sub/mystery.pdf", [[("Untitled Scribbles", 20),
                                   ("findable quokka content " * 20, 10)]])
    with patch("library.identify.crossref.query_bibliographic", new_callable=AsyncMock) as q:
        q.return_value = []
        stats = await index_folder(str(tmp_path), db)
    assert stats["unresolved"] == [os.path.join("sub", "mystery.pdf")]


@pytest.mark.asyncio
async def test_index_nonexistent_folder(db):
    stats = await index_folder("/definitely/not/a/folder", db)
    assert stats.get("error")


def test_file_hash_changes_with_content(tmp_path):
    f = tmp_path / "x.bin"
    f.write_bytes(b"one")
    h1 = file_hash(str(f))
    f.write_bytes(b"two")
    assert file_hash(str(f)) != h1
