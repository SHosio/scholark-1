"""Optional semantic search: fastembed installed at runtime into a
persistent side-directory (survives uvx venv rebuilds). Core scholark-1
never depends on fastembed or numpy."""

import math
import os
import shutil
import subprocess

from library import LIBS_DIR, ensure_libs_path

_model = None
_np = None
BM25_WEIGHT = 0.4
COSINE_WEIGHT = 0.6

# A paper with several strong passages used to take every result slot, hiding
# the rest of the library. Cap its share, then backfill if nothing else matched.
MAX_CHUNKS_PER_DOC = 2
# Chunks are 200-word windows overlapping by 50, and ids run in order within a
# document. Neighbouring ids repeat a quarter of their text, so a second chunk
# from the same paper has to sit this far away to be worth a slot.
MIN_CHUNK_GAP = 3
# Candidates pulled in by cosine alone. Must exceed limit * MAX_CHUNKS_PER_DOC
# by a wide margin, or one dominant paper starves the pool before the cap runs.
COSINE_CANDIDATES_PER_RESULT = 10
MIN_COSINE_CANDIDATES = 30


def semantic_available() -> bool:
    ensure_libs_path()
    try:
        import fastembed  # noqa: F401
        return True
    except ImportError:
        return False


def install_fastembed() -> tuple[bool, str]:
    os.makedirs(LIBS_DIR, exist_ok=True)
    if shutil.which("uv"):
        cmd = ["uv", "pip", "install", "--target", LIBS_DIR, "fastembed"]
    else:
        import sys
        cmd = [sys.executable, "-m", "pip", "install", "--target", LIBS_DIR, "fastembed"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return False, "Install timed out after 10 minutes."
    if result.returncode != 0:
        return False, f"Install failed:\n{result.stderr[-2000:]}"
    ensure_libs_path()
    return True, f"fastembed installed to {LIBS_DIR}."


def _get_model():
    global _model
    if _model is None:
        from fastembed import TextEmbedding
        _model = TextEmbedding()
    return _model


def embed_texts(texts: list[str]) -> list[list[float]]:
    return [list(v) for v in _get_model().embed(texts)]


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _get_numpy():
    """Import numpy once and hold the module.

    Imported lazily, not at module load, so that enabling semantic search
    activates it without restarting the server. Cached rather than re-imported
    per search: numpy is a C extension and does not survive being dropped from
    sys.modules and imported again."""
    global _np
    if _np is None:
        ensure_libs_path()
        try:
            import numpy
        except ImportError:
            return None
        _np = numpy
    return _np


def _cosine_scores_numpy(query_vec: list[float], db) -> dict | None:
    """Cosine of the query against every stored vector, in one matrix op.

    numpy arrives as a hard dependency of fastembed, so it is present wherever
    this runs. Returns None if it somehow is not, and the caller falls back to
    the pure-Python loop."""
    np = _get_numpy()
    if np is None:
        return None

    ids, buf = db.load_vectors_raw()
    if not ids:
        return {}
    matrix = np.frombuffer(buf, dtype=np.float32).reshape(len(ids), -1)
    query = np.asarray(query_vec, dtype=np.float32)

    norms = np.linalg.norm(matrix, axis=1)
    query_norm = np.linalg.norm(query)
    if query_norm == 0:
        return {cid: 0.0 for cid in ids}
    # Zero-norm rows would divide by zero; force their score to 0 instead.
    safe = np.where(norms == 0, 1.0, norms)
    scores = (matrix @ query) / (safe * query_norm)
    scores = np.where(norms == 0, 0.0, scores)
    return dict(zip(ids, scores.tolist()))


def _minmax(scores: dict) -> dict:
    if not scores:
        return {}
    lo, hi = min(scores.values()), max(scores.values())
    if hi == lo:
        return {k: 1.0 for k in scores}
    return {k: (v - lo) / (hi - lo) for k, v in scores.items()}


def hybrid_rerank(bm25_rows: list[dict], query: str, db, limit: int) -> list[dict]:
    """Blend BM25 rows with cosine similarity over stored vectors.

    0.4 BM25 / 0.6 cosine after min-max normalization. Rows outside the
    BM25 result set can enter via cosine (fetched from db by chunk_id).
    At most MAX_CHUNKS_PER_DOC chunks per paper, so one paper cannot fill
    the window. Leftovers backfill when too few papers matched."""
    query_vec = embed_texts([query])[0]
    cosine_scores = _cosine_scores_numpy(query_vec, db)
    if cosine_scores is None:
        cosine_scores = {
            chunk_id: _cosine(query_vec, vec) for chunk_id, vec in db.load_vectors()
        }
    pool = max(MIN_COSINE_CANDIDATES, limit * COSINE_CANDIDATES_PER_RESULT)
    top_cosine = sorted(cosine_scores, key=cosine_scores.get, reverse=True)[:pool]

    bm25_by_id = {r["chunk_id"]: r for r in bm25_rows}
    bm25_norm = _minmax({r["chunk_id"]: r["score"] for r in bm25_rows})
    cos_norm = _minmax({cid: cosine_scores.get(cid, 0.0) for cid in
                        set(top_cosine) | set(bm25_by_id)})

    candidate_ids = set(bm25_by_id) | set(top_cosine)
    blended = {
        cid: BM25_WEIGHT * bm25_norm.get(cid, 0.0)
             + COSINE_WEIGHT * cos_norm.get(cid, 0.0)
        for cid in candidate_ids
    }
    ranked_ids = sorted(blended, key=blended.get, reverse=True)

    out: list[dict] = []
    overflow: list[dict] = []
    kept_by_doc: dict = {}
    for cid in ranked_ids:
        if len(out) >= limit:
            break
        if cid in bm25_by_id:
            row = dict(bm25_by_id[cid])
        else:
            row = db.get_chunk_row(cid)
            if row is None:
                continue
        row["score"] = blended[cid]
        doc_id = row.get("doc_id")
        kept = kept_by_doc.setdefault(doc_id, [])
        crowded = len(kept) >= MAX_CHUNKS_PER_DOC
        overlapping = any(abs(cid - k) < MIN_CHUNK_GAP for k in kept)
        if crowded or overlapping:
            overflow.append(row)
        else:
            kept.append(cid)
            out.append(row)

    # Too few distinct papers matched; a short result is worse than a repeat.
    if len(out) < limit:
        out.extend(overflow[: limit - len(out)])
    return out
