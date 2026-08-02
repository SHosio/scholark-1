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


def test_install_fastembed_invokes_uv():
    with patch("library.semantic.subprocess.run") as run:
        run.return_value = MagicMock(returncode=0, stdout="ok", stderr="")
        ok, msg = semantic.install_fastembed()
    assert ok is True
    args = run.call_args[0][0]
    assert "--target" in args
    assert "fastembed" in args
