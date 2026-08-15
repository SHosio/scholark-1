"""SQLite storage for the local PDF library: documents, chunks, FTS5, vectors."""

import os
import sqlite3
import struct
from pathlib import Path

_DEFAULT_PATH = os.path.expanduser("~/.cache/scholark-1/library.db")

_DOC_KEYS = ("id", "path", "hash", "mtime", "doi", "title", "year", "status")

_VALID_STATUSES = {"resolved", "unresolved", "pending_resolution", "skipped"}


class LibraryDB:
    def __init__(self, db_path: str = _DEFAULT_PATH):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path)
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS documents (
              id INTEGER PRIMARY KEY,
              path TEXT UNIQUE NOT NULL,
              hash TEXT NOT NULL,
              mtime REAL NOT NULL,
              doi TEXT,
              title TEXT,
              year INTEGER,
              status TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chunks (
              id INTEGER PRIMARY KEY,
              doc_id INTEGER NOT NULL REFERENCES documents(id),
              page INTEGER NOT NULL,
              text TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
              text, content='chunks', content_rowid='id'
            );
            CREATE TABLE IF NOT EXISTS vectors (
              chunk_id INTEGER PRIMARY KEY REFERENCES chunks(id),
              embedding BLOB NOT NULL
            );
            """
        )
        self._conn.commit()

    def _row_to_doc(self, row) -> dict:
        return dict(zip(_DOC_KEYS, row))

    def upsert_document(self, path, file_hash, mtime, doi, title, year, status) -> int:
        if status not in _VALID_STATUSES:
            raise ValueError(f"Invalid status '{status}'; must be one of {_VALID_STATUSES}")
        doi_norm = doi.lower() if doi else None
        self._conn.execute(
            "INSERT INTO documents (path, hash, mtime, doi, title, year, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(path) DO UPDATE SET hash=excluded.hash, mtime=excluded.mtime, "
            "doi=excluded.doi, title=excluded.title, year=excluded.year, status=excluded.status",
            (path, file_hash, mtime, doi_norm, title, year, status),
        )
        self._conn.commit()
        return self._conn.execute(
            "SELECT id FROM documents WHERE path = ?", (path,)
        ).fetchone()[0]

    def get_document_by_path(self, path) -> dict | None:
        row = self._conn.execute(
            f"SELECT {', '.join(_DOC_KEYS)} FROM documents WHERE path = ?", (path,)
        ).fetchone()
        return self._row_to_doc(row) if row else None

    def get_document_by_doi(self, doi) -> dict | None:
        row = self._conn.execute(
            f"SELECT {', '.join(_DOC_KEYS)} FROM documents WHERE doi = ?", (doi.lower(),)
        ).fetchone()
        return self._row_to_doc(row) if row else None

    def find_documents_by_basename(self, name: str) -> list[dict]:
        rows = self._conn.execute(
            f"SELECT {', '.join(_DOC_KEYS)} FROM documents WHERE path LIKE '%/' || ?",
            (name,),
        ).fetchall()
        return [self._row_to_doc(row) for row in rows]

    def delete_document(self, doc_id) -> None:
        chunk_ids = [r[0] for r in self._conn.execute(
            "SELECT id FROM chunks WHERE doc_id = ?", (doc_id,)
        ).fetchall()]
        for cid in chunk_ids:
            self._conn.execute("DELETE FROM vectors WHERE chunk_id = ?", (cid,))
            self._conn.execute(
                "INSERT INTO chunks_fts(chunks_fts, rowid, text) "
                "SELECT 'delete', id, text FROM chunks WHERE id = ?", (cid,)
            )
        self._conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
        self._conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        self._conn.commit()

    def update_chunk_text(self, chunk_id: int, text: str) -> None:
        """Replace a chunk's text, refresh FTS, and drop its stale vector.

        The old embedding describes text that no longer exists, so it goes.
        The chunk then shows up in chunks_missing_vectors() and the next search
        re-embeds it.
        """
        self._conn.execute(
            "INSERT INTO chunks_fts(chunks_fts, rowid, text) "
            "SELECT 'delete', id, text FROM chunks WHERE id = ?", (chunk_id,)
        )
        self._conn.execute("UPDATE chunks SET text = ? WHERE id = ?", (text, chunk_id))
        self._conn.execute(
            "INSERT INTO chunks_fts(rowid, text) VALUES (?, ?)", (chunk_id, text)
        )
        self._conn.execute("DELETE FROM vectors WHERE chunk_id = ?", (chunk_id,))
        self._conn.commit()

    def delete_chunks(self, chunk_ids) -> int:
        """Remove chunks and their vectors, leaving the documents in place.

        chunks_fts is contentless, so the 'delete' command has to run while the
        row is still in chunks. One transaction for the whole batch.
        """
        ids = list(chunk_ids)
        if not ids:
            return 0
        for cid in ids:
            self._conn.execute("DELETE FROM vectors WHERE chunk_id = ?", (cid,))
            self._conn.execute(
                "INSERT INTO chunks_fts(chunks_fts, rowid, text) "
                "SELECT 'delete', id, text FROM chunks WHERE id = ?", (cid,)
            )
            self._conn.execute("DELETE FROM chunks WHERE id = ?", (cid,))
        self._conn.commit()
        return len(ids)

    def all_paths(self) -> list[str]:
        return [r[0] for r in self._conn.execute("SELECT path FROM documents").fetchall()]

    def stats(self) -> dict:
        counts = dict(self._conn.execute(
            "SELECT status, COUNT(*) FROM documents GROUP BY status"
        ).fetchall())
        return {
            "total": sum(counts.values()),
            "resolved": counts.get("resolved", 0),
            "unresolved": counts.get("unresolved", 0),
            "pending_resolution": counts.get("pending_resolution", 0),
            "skipped": counts.get("skipped", 0),
        }

    def set_document_doi(self, path, doi, title, year) -> None:
        self._conn.execute(
            "UPDATE documents SET doi = ?, title = ?, year = ?, status = 'resolved' "
            "WHERE path = ?",
            (doi.lower(), title, year, path),
        )
        self._conn.commit()

    def replace_chunks(self, doc_id: int, chunks: list[tuple[int, str]]) -> None:
        old_ids = [r[0] for r in self._conn.execute(
            "SELECT id FROM chunks WHERE doc_id = ?", (doc_id,)
        ).fetchall()]
        for cid in old_ids:
            self._conn.execute("DELETE FROM vectors WHERE chunk_id = ?", (cid,))
            self._conn.execute(
                "INSERT INTO chunks_fts(chunks_fts, rowid, text) "
                "SELECT 'delete', id, text FROM chunks WHERE id = ?", (cid,)
            )
        self._conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
        for page, text in chunks:
            cur = self._conn.execute(
                "INSERT INTO chunks (doc_id, page, text) VALUES (?, ?, ?)",
                (doc_id, page, text),
            )
            self._conn.execute(
                "INSERT INTO chunks_fts(rowid, text) VALUES (?, ?)",
                (cur.lastrowid, text),
            )
        self._conn.commit()

    @staticmethod
    def _fts_query(query: str) -> str:
        # Sanitize: keep alphanumeric terms, quote each, OR them together.
        # LLM callers reformulate freely, so lenient OR semantics fit best.
        terms = [t for t in "".join(
            c if c.isalnum() else " " for c in query
        ).split() if t]
        return " OR ".join(f'"{t}"' for t in terms)

    def search_chunks(self, query: str, limit: int = 8) -> list[dict]:
        fts = self._fts_query(query)
        if not fts:
            return []
        rows = self._conn.execute(
            "SELECT c.doc_id, d.path, d.doi, d.title, d.year, d.status, "
            "       c.page, c.text, -bm25(chunks_fts) AS score, c.id AS chunk_id "
            "FROM chunks_fts "
            "JOIN chunks c ON c.id = chunks_fts.rowid "
            "JOIN documents d ON d.id = c.doc_id "
            "WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT ?",
            (fts, limit),
        ).fetchall()
        keys = ("doc_id", "path", "doi", "title", "year", "status", "page", "text",
                "score", "chunk_id")
        return [dict(zip(keys, row)) for row in rows]

    def chunk_count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]

    def iter_chunks(self) -> list[tuple[int, str]]:
        return self._conn.execute("SELECT id, text FROM chunks ORDER BY id").fetchall()

    def chunks_missing_vectors(self) -> list[tuple[int, str]]:
        return self._conn.execute(
            "SELECT c.id, c.text FROM chunks c "
            "LEFT JOIN vectors v ON v.chunk_id = c.id "
            "WHERE v.chunk_id IS NULL ORDER BY c.id"
        ).fetchall()

    def store_vector(self, chunk_id: int, vector: list[float]) -> None:
        blob = struct.pack(f"{len(vector)}f", *vector)
        self._conn.execute(
            "INSERT OR REPLACE INTO vectors (chunk_id, embedding) VALUES (?, ?)",
            (chunk_id, blob),
        )
        self._conn.commit()

    def load_vectors(self) -> list[tuple[int, list[float]]]:
        rows = self._conn.execute(
            "SELECT chunk_id, embedding FROM vectors ORDER BY chunk_id"
        ).fetchall()
        out = []
        for chunk_id, blob in rows:
            n = len(blob) // 4
            out.append((chunk_id, list(struct.unpack(f"{n}f", blob))))
        return out

    def load_vectors_raw(self) -> tuple[list[int], bytes]:
        """Chunk ids plus every embedding as one contiguous float32 buffer.

        Skips the per-vector struct.unpack that load_vectors does, so numpy can
        read the whole matrix in one go. Same order as load_vectors."""
        rows = self._conn.execute(
            "SELECT chunk_id, embedding FROM vectors ORDER BY chunk_id"
        ).fetchall()
        return [r[0] for r in rows], b"".join(r[1] for r in rows)

    def vector_count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM vectors").fetchone()[0]

    def get_chunk_row(self, chunk_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT c.doc_id, d.path, d.doi, d.title, d.year, d.status, "
            "       c.page, c.text, 0.0, c.id "
            "FROM chunks c JOIN documents d ON d.id = c.doc_id WHERE c.id = ?",
            (chunk_id,),
        ).fetchone()
        if not row:
            return None
        keys = ("doc_id", "path", "doi", "title", "year", "status",
                "page", "text", "score", "chunk_id")
        return dict(zip(keys, row))
