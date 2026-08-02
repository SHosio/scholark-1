import pytest
from library.db import LibraryDB


@pytest.fixture
def db(tmp_path):
    return LibraryDB(db_path=str(tmp_path / "library.db"))


def test_upsert_and_get_by_path(db):
    doc_id = db.upsert_document(
        path="/pdfs/a.pdf", file_hash="abc", mtime=1.0,
        doi="10.1234/test", title="A Paper", year=2020, status="resolved",
    )
    doc = db.get_document_by_path("/pdfs/a.pdf")
    assert doc["id"] == doc_id
    assert doc["doi"] == "10.1234/test"
    assert doc["status"] == "resolved"


def test_upsert_same_path_updates(db):
    id1 = db.upsert_document("/pdfs/a.pdf", "abc", 1.0, None, None, None, "unresolved")
    id2 = db.upsert_document("/pdfs/a.pdf", "def", 2.0, "10.1/x", "T", 2021, "resolved")
    assert id1 == id2
    assert db.get_document_by_path("/pdfs/a.pdf")["hash"] == "def"


def test_get_by_doi_case_insensitive(db):
    db.upsert_document("/pdfs/a.pdf", "abc", 1.0, "10.1234/Test", "T", 2020, "resolved")
    assert db.get_document_by_doi("10.1234/test")["path"] == "/pdfs/a.pdf"


def test_get_missing_returns_none(db):
    assert db.get_document_by_path("/nope.pdf") is None
    assert db.get_document_by_doi("10.9/nope") is None


def test_delete_document(db):
    doc_id = db.upsert_document("/pdfs/a.pdf", "abc", 1.0, None, None, None, "unresolved")
    db.delete_document(doc_id)
    assert db.get_document_by_path("/pdfs/a.pdf") is None


def test_stats_and_all_paths(db):
    db.upsert_document("/pdfs/a.pdf", "a", 1.0, "10.1/a", "A", 2020, "resolved")
    db.upsert_document("/pdfs/b.pdf", "b", 1.0, None, None, None, "unresolved")
    db.upsert_document("/pdfs/c.pdf", "c", 1.0, None, None, None, "skipped")
    s = db.stats()
    assert s["total"] == 3
    assert s["resolved"] == 1
    assert s["unresolved"] == 1
    assert s["skipped"] == 1
    assert s["pending_resolution"] == 0
    assert sorted(db.all_paths()) == ["/pdfs/a.pdf", "/pdfs/b.pdf", "/pdfs/c.pdf"]


def test_set_document_doi(db):
    db.upsert_document("/pdfs/a.pdf", "a", 1.0, None, None, None, "unresolved")
    db.set_document_doi("/pdfs/a.pdf", "10.5/Fixed", "Fixed Title", 2019)
    doc = db.get_document_by_path("/pdfs/a.pdf")
    assert doc["doi"] == "10.5/fixed"
    assert doc["status"] == "resolved"


def test_upsert_invalid_status_raises_valueerror(db):
    with pytest.raises(ValueError, match="Invalid status"):
        db.upsert_document("/pdfs/a.pdf", "a", 1.0, None, None, None, "invalid_status")
