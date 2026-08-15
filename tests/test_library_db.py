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


def _add_doc_with_chunks(db, path, doi, chunks):
    doc_id = db.upsert_document(path, "h", 1.0, doi, "T", 2020,
                                "resolved" if doi else "unresolved")
    db.replace_chunks(doc_id, chunks)
    return doc_id


def test_replace_chunks_and_search(db):
    _add_doc_with_chunks(db, "/pdfs/a.pdf", "10.1/a",
                         [(1, "crowdsourcing platforms for behavioural research"),
                          (2, "unrelated section about statistics")])
    results = db.search_chunks("crowdsourcing")
    assert len(results) == 1
    assert results[0]["path"] == "/pdfs/a.pdf"
    assert results[0]["page"] == 1
    assert results[0]["doi"] == "10.1/a"
    assert "crowdsourcing" in results[0]["text"]


def test_replace_chunks_replaces_old(db):
    doc_id = _add_doc_with_chunks(db, "/pdfs/a.pdf", "10.1/a", [(1, "old topic zebra")])
    db.replace_chunks(doc_id, [(1, "new topic quokka")])
    assert db.search_chunks("zebra") == []
    assert len(db.search_chunks("quokka")) == 1


def test_search_multiword_query_is_lenient(db):
    _add_doc_with_chunks(db, "/pdfs/a.pdf", "10.1/a", [(1, "large language models in education")])
    # One matching term is enough (OR semantics)
    assert len(db.search_chunks("education elephants")) == 1


def test_search_special_characters_do_not_crash(db):
    _add_doc_with_chunks(db, "/pdfs/a.pdf", "10.1/a", [(1, "some text")])
    assert db.search_chunks('weird "query" AND (stuff) *') is not None


def test_search_empty_index(db):
    assert db.search_chunks("anything") == []


def test_chunk_count_and_iter(db):
    doc_id = _add_doc_with_chunks(db, "/pdfs/a.pdf", "10.1/a", [(1, "aaa"), (2, "bbb")])
    assert db.chunk_count() == 2
    ids_texts = db.iter_chunks()
    assert len(ids_texts) == 2
    assert ids_texts[0][1] == "aaa"


def test_delete_document_removes_chunks_from_search(db):
    doc_id = _add_doc_with_chunks(db, "/pdfs/a.pdf", "10.1/a", [(1, "findable zebra text")])
    db.delete_document(doc_id)
    assert db.search_chunks("zebra") == []


def test_store_and_load_vectors(db):
    doc_id = _add_doc_with_chunks(db, "/pdfs/a.pdf", "10.1/a", [(1, "aaa")])
    chunk_id = db.iter_chunks()[0][0]
    db.store_vector(chunk_id, [0.1, 0.2, 0.3])
    vectors = db.load_vectors()
    assert len(vectors) == 1
    assert vectors[0][0] == chunk_id
    assert vectors[0][1] == pytest.approx([0.1, 0.2, 0.3])
    assert db.vector_count() == 1


def test_update_chunk_text_refreshes_search_and_drops_stale_vector(db):
    _add_doc_with_chunks(db, "/pdfs/a.pdf", "10.1/a", [(1, "quokka text REFERENCES zebra")])
    chunk_id = db.iter_chunks()[0][0]
    db.store_vector(chunk_id, [0.1, 0.2])

    db.update_chunk_text(chunk_id, "quokka text")

    assert db.search_chunks("zebra") == []
    assert len(db.search_chunks("quokka")) == 1
    assert db.vector_count() == 0
    assert db.chunks_missing_vectors() == [(chunk_id, "quokka text")]


def test_delete_chunks_removes_rows_vectors_and_search_entries(db):
    _add_doc_with_chunks(db, "/pdfs/a.pdf", "10.1/a",
                         [(1, "keeper quokka text"), (9, "REFERENCES zebra listing")])
    keep_id, drop_id = [cid for cid, _ in db.iter_chunks()]
    db.store_vector(keep_id, [0.1, 0.2])
    db.store_vector(drop_id, [0.3, 0.4])

    db.delete_chunks([drop_id])

    assert db.search_chunks("zebra") == []
    assert len(db.search_chunks("quokka")) == 1
    assert db.chunk_count() == 1
    assert [cid for cid, _ in db.load_vectors()] == [keep_id]


def test_delete_chunks_leaves_the_document_row(db):
    doc_id = _add_doc_with_chunks(db, "/pdfs/a.pdf", "10.1/a", [(1, "only chunk")])
    db.delete_chunks([cid for cid, _ in db.iter_chunks()])
    assert db.get_document_by_path("/pdfs/a.pdf")["id"] == doc_id


def test_delete_chunks_empty_list_is_a_noop(db):
    _add_doc_with_chunks(db, "/pdfs/a.pdf", "10.1/a", [(1, "keeper text")])
    db.delete_chunks([])
    assert db.chunk_count() == 1


def test_chunks_missing_vectors(db):
    doc_id = _add_doc_with_chunks(db, "/pdfs/a.pdf", "10.1/a", [(1, "aaa"), (2, "bbb")])
    ids = [cid for cid, _ in db.iter_chunks()]
    db.store_vector(ids[0], [0.1, 0.2])
    missing = db.chunks_missing_vectors()
    assert missing == [(ids[1], "bbb")]
    db.store_vector(ids[1], [0.3, 0.4])
    assert db.chunks_missing_vectors() == []
