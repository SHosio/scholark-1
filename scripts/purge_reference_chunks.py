"""Remove bibliography chunks from an already-built library index.

Indexing before the reference-tail fix stored every bibliography page as a
searchable chunk. Those chunks rank well on BM25 and carry no findings. This
script deletes them in place.

Nothing is re-embedded. Surviving chunks keep their ids, so they keep their
vectors. The pass reads chunk text from SQLite and issues deletes, so it costs
seconds rather than a full re-index.

    uv run python scripts/purge_reference_chunks.py            # dry run
    uv run python scripts/purge_reference_chunks.py --apply
"""

import argparse
import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from library.db import LibraryDB  # noqa: E402
from library.extract import (  # noqa: E402
    MIN_PREFIX_WORDS,
    reference_span,
    text_before_reference_heading,
)


def plan_purge(db: LibraryDB) -> tuple[list[int], list[tuple[int, str]], int, int]:
    """Chunk ids to delete, chunks to truncate, and the document counts."""
    by_doc = collections.defaultdict(list)
    for chunk_id, doc_id, text in db._conn.execute(
        "SELECT id, doc_id, text FROM chunks ORDER BY id"
    ):
        by_doc[doc_id].append((chunk_id, text))

    doomed: list[int] = []
    truncate: list[tuple[int, str]] = []
    docs_with_refs = 0
    for chunks in by_doc.values():
        span = reference_span([text for _cid, text in chunks])
        if span is None:
            continue
        docs_with_refs += 1
        start, end = span
        # The heading chunk starts inside the conclusion. Keep that prose.
        head_id, head_text = chunks[start]
        prefix = text_before_reference_heading(head_text)
        if len(prefix.split()) >= MIN_PREFIX_WORDS:
            truncate.append((head_id, prefix))
        else:
            doomed.append(head_id)
        doomed.extend(cid for cid, _text in chunks[start + 1 : end])
    return doomed, truncate, docs_with_refs, len(by_doc)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=None, help="library.db path")
    parser.add_argument("--apply", action="store_true",
                        help="delete for real (default is a dry run)")
    args = parser.parse_args()

    db = LibraryDB(args.db) if args.db else LibraryDB()

    before_chunks = db.chunk_count()
    before_vectors = db.vector_count()
    doomed, truncate, docs_with_refs, total_docs = plan_purge(db)

    share = 100 * len(doomed) / before_chunks if before_chunks else 0.0
    print(f"documents              : {total_docs}")
    print(f"  with a bibliography  : {docs_with_refs}")
    print(f"chunks                 : {before_chunks}")
    print(f"  to delete            : {len(doomed)} ({share:.1f}%)")
    print(f"  to truncate          : {len(truncate)}")
    print(f"vectors                : {before_vectors}")

    if not doomed and not truncate:
        print("\nNothing to purge.")
        return 0

    if not args.apply:
        print("\nDry run. Re-run with --apply to change the index.")
        return 0

    removed = db.delete_chunks(doomed)
    for chunk_id, prefix in truncate:
        db.update_chunk_text(chunk_id, prefix)
    print(f"\ndeleted {removed} chunks, truncated {len(truncate)}")
    print(f"chunks remaining       : {db.chunk_count()}")
    print(f"vectors remaining      : {db.vector_count()}")
    print(f"  ({len(truncate)} truncated chunks re-embed on the next search)")
    print("running VACUUM to reclaim the file space")
    db._conn.execute("VACUUM")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
