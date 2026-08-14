import sys
import types
import pytest
from unittest.mock import MagicMock, patch
from library import semantic
from library.db import LibraryDB


@pytest.fixture
def db(tmp_path):
    return LibraryDB(db_path=str(tmp_path / "library.db"))


def test_semantic_available_false_without_fastembed():
    with patch.dict(sys.modules):
        sys.modules.pop("fastembed", None)
        with patch("builtins.__import__", side_effect=ImportError):
            assert semantic.semantic_available() is False


def _fake_fastembed(vectors_by_text):
    """Install a fake fastembed module whose TextEmbedding.embed returns
    fixed vectors per text."""
    mod = types.ModuleType("fastembed")

    class TextEmbedding:
        def __init__(self, *a, **kw):
            pass

        def embed(self, texts):
            return [vectors_by_text[t] for t in texts]

    mod.TextEmbedding = TextEmbedding
    return mod


def test_embed_texts_uses_fastembed():
    fake = _fake_fastembed({"hello": [1.0, 0.0]})
    with patch.dict(sys.modules, {"fastembed": fake}):
        semantic._model = None  # reset cached model
        assert semantic.embed_texts(["hello"]) == [[1.0, 0.0]]
        semantic._model = None


def test_hybrid_rerank_blends_scores(db):
    doc_id = db.upsert_document("/pdfs/a.pdf", "h", 1.0, "10.1/a", "T", 2020, "resolved")
    db.replace_chunks(doc_id, [(1, "alpha text"), (2, "beta text")])
    (id1, _), (id2, _) = db.iter_chunks()
    # Chunk 2 is semantically closest to the query, chunk 1 wins BM25
    db.store_vector(id1, [1.0, 0.0])
    db.store_vector(id2, [0.0, 1.0])
    bm25_rows = [
        {"doc_id": 1, "path": "/pdfs/a.pdf", "doi": "10.1/a", "title": "T",
         "year": 2020, "status": "resolved", "page": 1, "text": "alpha text",
         "score": 5.0, "chunk_id": id1},
        {"doc_id": 1, "path": "/pdfs/a.pdf", "doi": "10.1/a", "title": "T",
         "year": 2020, "status": "resolved", "page": 2, "text": "beta text",
         "score": 1.0, "chunk_id": id2},
    ]
    fake = _fake_fastembed({"query": [0.0, 1.0]})
    with patch.dict(sys.modules, {"fastembed": fake}):
        semantic._model = None
        ranked = semantic.hybrid_rerank(bm25_rows, "query", db, limit=2)
        semantic._model = None
    # Cosine 1.0 for chunk 2 at weight 0.6 beats chunk 1's BM25 edge at 0.4
    assert ranked[0]["chunk_id"] == id2


def test_hybrid_rerank_tolerates_missing_vector(db):
    doc_id = db.upsert_document("/pdfs/a.pdf", "h", 1.0, "10.1/a", "T", 2020, "resolved")
    db.replace_chunks(doc_id, [(1, "alpha text"), (2, "beta text")])
    (id1, _), (id2, _) = db.iter_chunks()
    # Only chunk 1 has a stored vector; chunk 2 is a newly indexed chunk
    # that was never embedded (e.g. added after enable_semantic_search ran).
    db.store_vector(id1, [1.0, 0.0])
    bm25_rows = [
        {"doc_id": 1, "path": "/pdfs/a.pdf", "doi": "10.1/a", "title": "T",
         "year": 2020, "status": "resolved", "page": 1, "text": "alpha text",
         "score": 1.0, "chunk_id": id1},
        {"doc_id": 1, "path": "/pdfs/a.pdf", "doi": "10.1/a", "title": "T",
         "year": 2020, "status": "resolved", "page": 2, "text": "beta text",
         "score": 5.0, "chunk_id": id2},
    ]
    fake = _fake_fastembed({"query": [1.0, 0.0]})
    with patch.dict(sys.modules, {"fastembed": fake}):
        semantic._model = None
        ranked = semantic.hybrid_rerank(bm25_rows, "query", db, limit=2)
        semantic._model = None
    ranked_ids = {row["chunk_id"] for row in ranked}
    assert id1 in ranked_ids
    assert id2 in ranked_ids  # vectorless chunk still competes, on BM25 alone


def test_hybrid_rerank_caps_chunks_per_document(db):
    """One paper must not consume the whole result window.

    Before the cap, a paper with many strong chunks took every slot and hid
    every other paper in the library.
    """
    hog = db.upsert_document("/pdfs/hog.pdf", "h", 1.0, "10.1/hog", "Hog", 2020,
                             "resolved")
    db.replace_chunks(hog, [(p, "alpha text %d" % p) for p in range(1, 6)])
    other_ids = []
    for n in ("b", "c", "d"):
        did = db.upsert_document("/pdfs/%s.pdf" % n, "h", 1.0, "10.1/%s" % n,
                                 n.upper(), 2020, "resolved")
        other_ids.append(did)
        db.replace_chunks(did, [(1, "alpha text %s" % n)])

    bm25_rows = []
    for cid, text in db.iter_chunks():
        row = db.get_chunk_row(cid)
        # The hogging paper wins BM25 outright on every one of its chunks
        row["score"] = 10.0 if row["doc_id"] == hog else 1.0
        bm25_rows.append(row)
        db.store_vector(cid, [1.0, 0.0])

    fake = _fake_fastembed({"query": [1.0, 0.0]})
    with patch.dict(sys.modules, {"fastembed": fake}):
        semantic._model = None
        ranked = semantic.hybrid_rerank(bm25_rows, "query", db, limit=4)
        semantic._model = None

    assert len(ranked) == 4
    from collections import Counter
    per_doc = Counter(r["doc_id"] for r in ranked)
    assert per_doc[hog] <= semantic.MAX_CHUNKS_PER_DOC
    assert len(per_doc) >= 3  # the other papers get in


def test_hybrid_rerank_skips_overlapping_neighbour_chunks(db):
    """The second chunk kept for a paper must not overlap the first.

    Chunking uses 200-word windows with 50 words of overlap, so consecutive
    chunks repeat a quarter of their text and read as the same passage.
    """
    doc = db.upsert_document("/pdfs/a.pdf", "h", 1.0, "10.1/a", "A", 2020,
                             "resolved")
    db.replace_chunks(doc, [(1, "alpha text %d" % p) for p in range(1, 9)])
    chunk_ids = [cid for cid, _ in db.iter_chunks()]
    bm25_rows = []
    for rank, cid in enumerate(chunk_ids):
        row = db.get_chunk_row(cid)
        row["score"] = 10.0 - rank  # chunks 1 and 2 are adjacent and top-scoring
        bm25_rows.append(row)
        db.store_vector(cid, [1.0, 0.0])

    fake = _fake_fastembed({"query": [1.0, 0.0]})
    with patch.dict(sys.modules, {"fastembed": fake}):
        semantic._model = None
        ranked = semantic.hybrid_rerank(bm25_rows, "query", db, limit=2)
        semantic._model = None

    kept = [r["chunk_id"] for r in ranked]
    assert kept[0] == chunk_ids[0]
    assert abs(kept[1] - kept[0]) >= semantic.MIN_CHUNK_GAP


def test_hybrid_rerank_fills_limit_when_only_one_document_matches(db):
    """The cap must not shrink results when there is nothing else to show."""
    only = db.upsert_document("/pdfs/only.pdf", "h", 1.0, "10.1/o", "O", 2020,
                              "resolved")
    db.replace_chunks(only, [(p, "alpha text %d" % p) for p in range(1, 6)])
    bm25_rows = []
    for cid, _text in db.iter_chunks():
        row = db.get_chunk_row(cid)
        row["score"] = 1.0
        bm25_rows.append(row)
        db.store_vector(cid, [1.0, 0.0])

    fake = _fake_fastembed({"query": [1.0, 0.0]})
    with patch.dict(sys.modules, {"fastembed": fake}):
        semantic._model = None
        ranked = semantic.hybrid_rerank(bm25_rows, "query", db, limit=4)
        semantic._model = None

    assert len(ranked) == 4
    assert {r["doc_id"] for r in ranked} == {only}


def test_cosine_scores_match_between_numpy_and_pure_python(db):
    """The numpy path is an optimization, so it must not change ranking.

    numpy ships as a hard dependency of fastembed, so it is present whenever
    hybrid_rerank runs. The pure-Python path stays as a fallback and both must
    agree.
    """
    doc = db.upsert_document("/pdfs/a.pdf", "h", 1.0, "10.1/a", "A", 2020,
                             "resolved")
    db.replace_chunks(doc, [(1, "chunk %d" % p) for p in range(1, 13)])
    vectors = {}
    for n, (cid, _) in enumerate(db.iter_chunks()):
        vec = [float((n * 7) % 11) - 5.0, float((n * 3) % 5) - 2.0, float(n % 4)]
        db.store_vector(cid, vec)
        vectors[cid] = vec
    query = [1.5, -2.0, 0.25]

    fast = semantic._cosine_scores_numpy(query, db)
    slow = {cid: semantic._cosine(query, vec)
            for cid, vec in db.load_vectors()}

    assert fast is not None
    assert set(fast) == set(slow)
    for cid in slow:
        assert abs(fast[cid] - slow[cid]) < 1e-5


def test_cosine_scores_numpy_returns_none_without_numpy(db):
    """Falls back cleanly rather than raising when numpy is absent."""
    doc = db.upsert_document("/pdfs/a.pdf", "h", 1.0, "10.1/a", "A", 2020,
                             "resolved")
    db.replace_chunks(doc, [(1, "chunk")])
    for cid, _ in db.iter_chunks():
        db.store_vector(cid, [1.0, 0.0])
    # Drop the cached module so the import is retried, then put it back. numpy
    # is a C extension: once evicted it cannot be imported again in-process.
    saved = semantic._np
    semantic._np = None
    try:
        with patch("builtins.__import__", side_effect=ImportError):
            assert semantic._cosine_scores_numpy([1.0, 0.0], db) is None
    finally:
        semantic._np = saved


def test_cosine_scores_numpy_handles_empty_library(db):
    assert semantic._cosine_scores_numpy([1.0, 0.0], db) == {}


def test_install_fastembed_invokes_uv():
    with patch("library.semantic.subprocess.run") as run:
        run.return_value = MagicMock(returncode=0, stdout="ok", stderr="")
        ok, msg = semantic.install_fastembed()
    assert ok is True
    args = run.call_args[0][0]
    assert "--target" in args
    assert "fastembed" in args
