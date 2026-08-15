"""Walk a PDF folder and keep the library index in sync, incrementally."""

import hashlib
import os

from apis import openalex
from library.db import LibraryDB
from library.extract import (
    ExtractionError,
    chunk_pages,
    extract_pages,
    strip_reference_tail,
)
from library.identify import resolve_identity

FIRST_PAGES_FOR_ID = 2


def file_hash(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


async def index_folder(folder: str, db: LibraryDB) -> dict:
    folder = os.path.expanduser(folder)
    if not os.path.isdir(folder):
        return {"error": f"folder not found: {folder}"}

    stats = {"new": 0, "updated": 0, "unchanged": 0, "removed": 0,
             "skipped": [], "resolved": 0, "unresolved": [], "pending": [],
             "retracted": []}

    pdf_paths = []
    for root, _dirs, files in os.walk(folder):
        for name in sorted(files):
            if name.lower().endswith(".pdf"):
                pdf_paths.append(os.path.join(root, name))

    # Remove index entries whose files vanished
    current = set(pdf_paths)
    for known_path in db.all_paths():
        if known_path not in current:
            doc = db.get_document_by_path(known_path)
            db.delete_document(doc["id"])
            stats["removed"] += 1

    for path in pdf_paths:
        name = os.path.relpath(path, folder)
        mtime = os.path.getmtime(path)
        existing = db.get_document_by_path(path)

        # Cheap check first (mtime), hash only when mtime moved.
        # pending_resolution files retry every run regardless.
        if existing and existing["status"] != "pending_resolution":
            if existing["mtime"] == mtime:
                stats["unchanged"] += 1
                continue
            fhash = file_hash(path)
            if existing["hash"] == fhash:
                db.upsert_document(path, fhash, mtime, existing["doi"],
                                   existing["title"], existing["year"],
                                   existing["status"])
                stats["unchanged"] += 1
                continue
        fhash = file_hash(path)

        try:
            pages = extract_pages(path)
        except ExtractionError:
            db.upsert_document(path, fhash, mtime, None, None, None, "skipped")
            stats["skipped"].append(name)
            continue

        chunks = strip_reference_tail(chunk_pages(pages))
        if not chunks:
            db.upsert_document(path, fhash, mtime, None, None, None, "skipped")
            stats["skipped"].append(name)
            continue

        first_text = "\n".join(pages[:FIRST_PAGES_FOR_ID])
        identity = await resolve_identity(path, first_text)

        doc_id = db.upsert_document(
            path, fhash, mtime, identity["doi"], identity["title"],
            identity["year"], identity["status"],
        )
        db.replace_chunks(doc_id, chunks)

        stats["updated" if existing else "new"] += 1
        if identity["status"] == "resolved":
            stats["resolved"] += 1
            # Fresh check, never stored (retraction status must not be cached)
            if await openalex.is_retracted(identity["doi"]) is True:
                stats["retracted"].append((name, identity["doi"]))
        elif identity["status"] == "pending_resolution":
            stats["pending"].append(name)
        else:
            stats["unresolved"].append(name)

    return stats
