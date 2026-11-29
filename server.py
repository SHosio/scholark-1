"""Scholark-1, your autonomous research intelligence.

An MCP server for deep academic literature work.
Searches Semantic Scholar, OpenAlex, Crossref, and Europe PMC.
Finds open access PDFs via Unpaywall.
Returns human-readable results with source attribution and cross-source deduplication.
All results should be manually verified.
"""

import asyncio
import os
import re
from dotenv import load_dotenv
from fastmcp import FastMCP

load_dotenv()
from apis import semantic_scholar, crossref, openalex, pubmed, unpaywall
from apis.errors import SourceUnavailable, RateLimited
from cache import CacheDB
from library.db import LibraryDB
from library.indexer import index_folder
from library import ensure_libs_path
from library import semantic as lib_semantic
import session_log
from session_log import logged

ensure_libs_path()

ALL_SOURCES = "Semantic Scholar, OpenAlex, Crossref, and Europe PMC"

_SERVER_LOGGING = (
    "SESSION LOGGING: This server writes `.scholark-1/session-log.md` in the project "
    "folder itself. Never write to that file.\n\n"
)

_CLIENT_LOGGING = (
    "SESSION LOGGING (reproducibility artifact): After each scholark-1 tool call in a "
    "Claude Code project, append one line to `.scholark-1/session-log.md` in the project "
    "root. Required format, one line per call:\n"
    "  - YYYY-MM-DD HH:MM:SS | tool_name | one-sentence summary including any DOIs returned\n"
    "Use ISO-style local date and time with seconds (e.g. `2026-05-02 14:31:07`). Always "
    "include the date, so that log lines from a previous day stay readable in "
    "context. On first write, create the `.scholark-1/` folder and append `.scholark-1/` "
    "to the project's `.gitignore` with a short comment noting it was added by scholark-1. "
    "Skip logging if there is no clear project root (for example, the user is at $HOME) or "
    "if the user has explicitly said they don't want session tracking. The log is for the "
    "user's own reproducibility and reflection. It records what was searched, what was "
    "returned and what was considered when writing this paper.\n\n"
)

_INSTRUCTIONS_HEAD = (
    "Scholark-1 searches academic databases and returns paper metadata. "
    f"IMPORTANT: All results come from external APIs ({ALL_SOURCES}, plus Unpaywall for OA) "
    "and should be treated as potentially incomplete. Always tell the user which "
    "source provided each result. If data is missing or a fallback source was used, "
    "say so explicitly. Never present these results as exhaustive. Recommend that the "
    "user verify important findings manually.\n\n"
    "RETRACTIONS: fetch_paper_details cross-checks every DOI against OpenAlex's "
    "retraction flag, and search results may carry a RETRACTED marker. If any result "
    "contains a retraction alert, surface it to the user prominently and immediately. "
    "Never bury it, summarize it away, or present a retracted paper as citable "
    "evidence.\n\n"
    "METADATA INTEGRITY (CRITICAL): Never silently override, correct, or substitute "
    "metadata returned by these tools (author names, titles, dates) with your own "
    "knowledge. The API data is authoritative. If a returned author name differs from "
    "what you expect, use the returned name and never replace it with a more famous "
    "researcher's name. Only flag a potential metadata issue to the user if the data "
    "is clearly garbled or fields are missing. When metadata looks normal, use it as-is "
    "without comment.\n\n"
)

_INSTRUCTIONS_TAIL = (
    "LOCAL LIBRARY: When SCHOLARK_PDF_DIR is configured, search_local_pdfs "
    "searches the user's own PDFs. The index stays in sync automatically, "
    "since every search re-indexes the folder first, so new, changed, or "
    "removed files are picked up without a separate step. Results marked "
    "'unresolved identity' have no verified DOI. Cite them by filename only "
    "and never invent bibliographic details for them. For resolved results, "
    "get BibTeX via doi_to_bibtex. Retraction alerts from index_local_pdfs "
    "or search_local_pdfs follow the same rule as above: surface them "
    "prominently and immediately."
)


def build_instructions(server_logs: bool) -> str:
    """Return the server instructions. Only the session logging paragraph differs."""
    logging = _SERVER_LOGGING if server_logs else _CLIENT_LOGGING
    return _INSTRUCTIONS_HEAD + logging + _INSTRUCTIONS_TAIL


mcp = FastMCP(
    "scholark-1",
    instructions=build_instructions(session_log.project_dir() is not None),
)

# Lazy-initialized cache, which avoids creating SQLite DB on import (important for tests)
_cache: CacheDB | None = None


def _get_cache() -> CacheDB:
    global _cache
    if _cache is None:
        _cache = CacheDB()
    return _cache


# Lazy-initialized library, which avoids creating SQLite DB on import (important for tests)
_library: LibraryDB | None = None

_NO_FOLDER_MSG = (
    "No local PDF folder configured.\n\n"
    "Add the folder to your .env:\n\n"
    "  SCHOLARK_PDF_DIR=~/Documents/pdf-dump\n\n"
    "Then run index_local_pdfs. All other Scholark tools work without this."
)


def _get_library() -> LibraryDB:
    global _library
    if _library is None:
        _library = LibraryDB()
    return _library


def _pdf_dir() -> str | None:
    # Read at call time, matching apis.contact_email behavior
    return os.environ.get("SCHOLARK_PDF_DIR") or None


def _library_in_use() -> bool:
    return bool(_pdf_dir()) or os.path.exists(
        os.path.expanduser("~/.cache/scholark-1/library.db")
    )


def _local_copy_note(dois: list[str]) -> str:
    """Lines marking DOIs held in the local PDF library. Never raises, never
    interferes with the primary result."""
    if not _library_in_use():
        return ""
    try:
        lib = _get_library()
        lines = []
        for doi in dois:
            doc = lib.get_document_by_doi(doi)
            if doc:
                lines.append(f"✓ full text on this machine at {doc['path']} (DOI {doi})")
        return "\n".join(lines)
    except Exception:
        return ""


def _embed_missing_chunks(lib: LibraryDB) -> int:
    """Embed chunks that have no stored vector yet. Returns count embedded."""
    todo = lib.chunks_missing_vectors()
    for start in range(0, len(todo), 64):
        batch = todo[start : start + 64]
        vectors = lib_semantic.embed_texts([text for _, text in batch])
        for (chunk_id, _), vec in zip(batch, vectors):
            lib.store_vector(chunk_id, vec)
    return len(todo)


_FLAG_PREFIXES = ("  ⚠ RETRACTED", "  Type: preprint")


def _carry_flags(kept_lines: list[str], dropped_block: str) -> None:
    """Copy flag lines from a dropped duplicate into the kept block.

    A flag line starts with one of _FLAG_PREFIXES. Each flag the kept block
    lacks is inserted right after its title line, in the dropped block's order.
    """
    insert_at = 1
    for line in dropped_block.split("\n"):
        prefix = next((p for p in _FLAG_PREFIXES if line.startswith(p)), None)
        if prefix is None:
            continue
        if any(k.startswith(prefix) for k in kept_lines):
            continue
        kept_lines.insert(insert_at, line)
        insert_at += 1


def _deduplicate_results(sections: list[str]) -> tuple[list[str], int]:
    """Remove duplicate papers across sections based on DOI.

    Papers are split on double newlines within each section. DOIs are extracted
    via regex. First occurrence wins (source order: SS > OpenAlex > Crossref >
    Europe PMC). Papers without a real DOI are always kept. When a duplicate is
    dropped, its retraction and preprint lines move to the kept copy.
    """
    seen_dois: dict[str, list[str]] = {}
    # Each entry is either a finished section string or (header, kept blocks as line lists)
    parsed: list[str | tuple[str, list[list[str]]]] = []
    total_removed = 0

    for section in sections:
        # Split section into header + individual paper blocks
        blocks = section.split("\n\n")
        header = blocks[0]
        papers = blocks[1:] if len(blocks) > 1 else []

        # If this is an "unavailable" section (no papers), keep as-is
        if not papers or "unavailable" in header.lower():
            parsed.append(section)
            continue

        kept: list[list[str]] = []
        for paper in papers:
            doi_match = re.search(r"DOI: (10\.\S+)", paper)
            if doi_match:
                doi = doi_match.group(1).lower().rstrip(".,;")
                if doi in seen_dois:
                    _carry_flags(seen_dois[doi], paper)
                    total_removed += 1
                    continue
                lines = paper.split("\n")
                seen_dois[doi] = lines
                kept.append(lines)
            else:
                kept.append(paper.split("\n"))
        parsed.append((header, kept))

    deduped_sections: list[str] = []
    for entry in parsed:
        if isinstance(entry, str):
            deduped_sections.append(entry)
            continue
        header, kept = entry
        if kept:
            deduped_sections.append(header + "\n\n" + "\n\n".join("\n".join(b) for b in kept))
        else:
            deduped_sections.append(f"{header}\n(all results were duplicates of earlier sources)")

    return deduped_sections, total_removed


def _unavailable_section(name: str, error: SourceUnavailable) -> str:
    """Section for a source that failed. Names the Semantic Scholar key when it would help."""
    line = f"{name} unavailable ({error.reason})."
    if (
        name == "Semantic Scholar"
        and isinstance(error, RateLimited)
        and not os.environ.get("SEMANTIC_SCHOLAR_API_KEY")
    ):
        line += " A free API key in SEMANTIC_SCHOLAR_API_KEY raises the limit."
    return f"=== {name} ===\n{line}"


async def _try_source(source_fn, name, query, limit, compact=False):
    """Try a search source, return formatted section string."""
    try:
        return f"=== {name} Results ===\n\n{await source_fn(query, limit, compact=compact)}"
    except SourceUnavailable as e:
        return _unavailable_section(name, e)


async def _retraction_note(doi: str) -> str:
    """Cross-check a DOI against OpenAlex's retraction flag.

    Always run fresh (never cached), since retraction status can change after a
    paper's metadata was cached.
    """
    retracted = await openalex.is_retracted(doi)
    if retracted is True:
        return (
            "⚠ RETRACTION ALERT: OpenAlex marks this paper as RETRACTED. "
            "Do not cite it as valid evidence. Verify at the publisher page "
            "or Retraction Watch before any use."
        )
    if retracted is False:
        return "Retraction check (OpenAlex): no retraction record found."
    return "Retraction check: could not verify (paper not in OpenAlex or OpenAlex unavailable)."


@mcp.tool()
@logged
async def search_papers(query: str, limit: int = 5) -> str:
    """Search for academic papers across multiple databases.

    Searches Semantic Scholar, OpenAlex, Crossref, and Europe PMC in parallel.
    Results are deduplicated by DOI across sources. Returns compact results
    (no abstracts). Use fetch_paper_details for full abstracts and metadata.

    Args:
        query: Search query (natural language or keywords)
        limit: Max results per source (default 5)
    """
    results = await asyncio.gather(
        _try_source(semantic_scholar.search, "Semantic Scholar", query, limit, compact=True),
        _try_source(openalex.search, "OpenAlex", query, limit, compact=True),
        _try_source(crossref.search, "Crossref", query, limit, compact=True),
        _try_source(pubmed.search, "Europe PMC", query, limit, compact=True),
    )

    sections, dupes_removed = _deduplicate_results(list(results))

    all_dois = re.findall(r"DOI: (10\.\S+)", "\n\n".join(sections))
    local_note = _local_copy_note([d.rstrip(".,;").lower() for d in all_dois])

    note = (
        f"---\nNote: Results from {ALL_SOURCES}. "
        "These may not be exhaustive. Verify important references manually."
    )
    if dupes_removed:
        note += f"\n({dupes_removed} duplicate paper(s) removed across sources.)"
    if local_note:
        note += f"\n\nLocal library:\n{local_note}"

    sections.append(note)
    return "\n\n".join(sections)


MAX_BATCH = 10
_BATCH_CONCURRENCY = 3


@mcp.tool()
@logged
async def fetch_paper_details(paper_id: str) -> str:
    """Get detailed metadata for a specific paper.

    Tries Semantic Scholar first, then falls back through OpenAlex, Crossref,
    and Europe PMC for DOI-shaped identifiers. A DOI may be bare, a doi.org
    URL, or carry a 'doi:' prefix.

    IMPORTANT: Use returned metadata (authors, titles, dates) exactly as-is.
    Never substitute author names with different names from your training data,
    even if a name resembles a more well-known researcher.

    Args:
        paper_id: DOI (e.g. '10.1234/test', 'https://doi.org/10.1234/test',
            'doi:10.1234/test'), Semantic Scholar ID, or prefixed ID
    """
    return await _fetch_details(paper_id)


@mcp.tool()
@logged
async def fetch_papers_details(paper_ids: list[str]) -> str:
    """Get detailed metadata for several papers in one call.

    Each identifier goes through the same lookup as fetch_paper_details.
    Results come back in input order, one block per identifier. At most
    10 identifiers are processed per call.

    IMPORTANT: Use returned metadata (authors, titles, dates) exactly as-is.
    Never substitute author names with different names from your training data.

    Args:
        paper_ids: DOIs (any form), Semantic Scholar IDs, or prefixed IDs
    """
    if not paper_ids:
        return "Please provide at least one DOI or paper ID."

    batch = paper_ids[:MAX_BATCH]
    gate = asyncio.Semaphore(_BATCH_CONCURRENCY)

    async def one(paper_id: str) -> str:
        async with gate:
            return f"### {paper_id}\n{await _fetch_details(paper_id)}"

    blocks = await asyncio.gather(*(one(pid) for pid in batch))
    result = "\n\n=====\n\n".join(blocks)
    if len(paper_ids) > MAX_BATCH:
        result += (
            f"\n\nNote: {MAX_BATCH} of {len(paper_ids)} identifiers processed. "
            "Send the rest in another call."
        )
    return result


async def _fetch_details(paper_id: str) -> str:
    """Look up one paper, with cache, fallback chain and retraction check."""
    # Normalize first so URL and doi: forms count as DOIs
    normalized_id = crossref.normalize_doi(paper_id)
    is_doi = bool(re.match(r"^10\.\d{4,}/", normalized_id))
    if not is_doi:
        normalized_id = paper_id
    cache_key = f"paper_details:{normalized_id.lower()}"
    cache = _get_cache()

    # Check cache for DOI-shaped identifiers
    if is_doi:
        cached = cache.get(cache_key)
        if cached:
            retraction = await _retraction_note(normalized_id)
            local_note = _local_copy_note([normalized_id])
            result = (
                cached
                + f"\n\n{retraction}"
                + (f"\n{local_note}" if local_note else "")
                + "\n\n---\nNote: Cached result. Verify against the original publication."
            )
            return result

    # Sequential fallback chain
    fallback_chain = [
        (semantic_scholar.get_paper_details, "Semantic Scholar"),
    ]

    # Only add DOI-capable sources if we have a DOI
    if is_doi:
        fallback_chain.extend([
            (openalex.get_paper_details, "OpenAlex"),
            (crossref.get_paper_details, "Crossref"),
            (pubmed.get_paper_details, "Europe PMC"),
        ])

    for source_fn, name in fallback_chain:
        try:
            result = await source_fn(normalized_id)
            if is_doi:
                # Cache the metadata only; the retraction check runs fresh on
                # every call because retraction status can change.
                cache.put(cache_key, result, name)
                retraction = await _retraction_note(normalized_id)
                result = result + f"\n\n{retraction}"
                local_note = _local_copy_note([normalized_id])
                if local_note:
                    result += f"\n{local_note}"
            fallback_note = " (fallback)" if name != "Semantic Scholar" else ""
            return (
                result + f"\n\n---\nNote: Data from {name}{fallback_note}. Verify against the original publication."
                "\nUse author names and metadata exactly as returned. Never substitute them from training data."
            )
        except SourceUnavailable:
            continue

    if not is_doi:
        return (
            f"Could not find paper '{paper_id}' in Semantic Scholar.\n"
            "This doesn't look like a DOI, so fallback was skipped.\n"
            "Try using a DOI or Semantic Scholar paper ID."
        )

    return (
        f"Could not find paper '{paper_id}' in any source.\n"
        "Please check the identifier and try again."
    )


@mcp.tool()
@logged
async def search_by_topic(
    topic: str,
    year_start: int | None = None,
    year_end: int | None = None,
    limit: int = 5,
) -> str:
    """Search for papers by topic with optional year range filtering.

    Searches Semantic Scholar, OpenAlex, and Europe PMC in parallel (all
    support year filtering); results are deduplicated by DOI across sources.
    Falls back to Crossref (no year filtering) only if all three are
    unavailable.

    Args:
        topic: Research topic or keywords
        year_start: Start year filter (optional)
        year_end: End year filter (optional)
        limit: Max results per source (default 5)
    """
    async def _try_topic_source(source_fn, name):
        try:
            result = await source_fn(
                topic, year_start=year_start, year_end=year_end, limit=limit, compact=True
            )
            return f"=== {name} Results ===\n\n{result}"
        except SourceUnavailable as e:
            return _unavailable_section(name, e)

    results = await asyncio.gather(
        _try_topic_source(semantic_scholar.search_by_topic, "Semantic Scholar"),
        _try_topic_source(openalex.search_by_topic, "OpenAlex"),
        _try_topic_source(pubmed.search_by_topic, "Europe PMC"),
    )

    # Crossref fallback only when every year-capable source came back empty
    all_unavailable = all("unavailable" in section for section in results)
    if all_unavailable:
        try:
            result = await crossref.search(topic, limit=limit, compact=True)
            note = "(Crossref fallback"
            if year_start or year_end:
                note += ", year filtering not applied"
            note += ")"
            return (
                f"{note}\n\n{result}\n\n---\n"
                "Note: Results from Crossref fallback. Verify important references."
            )
        except SourceUnavailable:
            return "No sources returned results for this topic."

    sections, dupes_removed = _deduplicate_results(list(results))

    note = (
        "---\nNote: Results from Semantic Scholar, OpenAlex, and Europe PMC. "
        "These may not be exhaustive. Verify important references manually."
    )
    if dupes_removed:
        note += f"\n({dupes_removed} duplicate paper(s) removed across sources.)"

    sections.append(note)
    return "\n\n".join(sections)


@mcp.tool()
@logged
async def get_citation_context(paper_id: str, limit: int = 10) -> str:
    """See how other papers cite a given paper, with the actual sentences where they reference it.

    Shows who cited the paper and what they said about it. Useful for understanding
    how a finding was received: supported, criticized, extended, or just mentioned
    in passing. Only available via Semantic Scholar.

    This tool can return a lot of text. Place its output at the end of your response,
    under a "Citation Context" heading.

    Args:
        paper_id: DOI (e.g. '10.1234/test') or Semantic Scholar paper ID
        limit: Max citing papers to return (default 10)
    """
    cache = _get_cache()
    cache_key = f"citation_context:{paper_id}:{limit}"
    cached = cache.get(cache_key)
    if cached:
        return cached + "\n\n(Cached result. Citation contexts may have changed.)"

    try:
        result = await semantic_scholar.get_citation_context(paper_id, limit=limit)
        cache.put(cache_key, result, "Semantic Scholar")
        return result
    except SourceUnavailable as e:
        return f"Could not get citation context for '{paper_id}'. {e.reason}"


@mcp.tool()
@logged
async def doi_to_bibtex(doi: str) -> str:
    """Convert a DOI to a BibTeX entry via content negotiation.

    Accepts DOI in various formats: bare (10.1234/test), URL (https://doi.org/10.1234/test),
    or prefixed (doi:10.1234/test).

    Args:
        doi: The DOI to look up
    """
    normalized = crossref.normalize_doi(doi)
    if not normalized:
        return "Please provide a DOI."

    cache = _get_cache()
    cached = cache.get(f"bibtex:{normalized}")
    if cached:
        return cached

    try:
        result = await crossref.get_bibtex(doi)
        cache.put(f"bibtex:{normalized}", result, "crossref")
        return result
    except SourceUnavailable as e:
        return f"Could not retrieve BibTeX for DOI '{normalized}'. {e.reason}"


@mcp.tool()
@logged
async def find_open_access(doi: str) -> str:
    """Find open access versions of a paper by DOI via Unpaywall.

    Returns OA status, PDF links, host type (repository/publisher), version
    (published/accepted/submitted), and license info.

    Needs UNPAYWALL_EMAIL in your .env, which is just your email address with no signup.
    All other tools work without it.

    Args:
        doi: The DOI to look up (e.g. '10.1234/test')
    """
    normalized = crossref.normalize_doi(doi)
    if not normalized:
        return "Please provide a valid DOI."

    cache = _get_cache()
    cached = cache.get(f"unpaywall:{normalized}")
    if cached:
        return cached + "\n\n[Source: Unpaywall (cached)]"

    try:
        result = await unpaywall.find_open_access(normalized)
        cache.put(f"unpaywall:{normalized}", result, "Unpaywall")
        return result
    except SourceUnavailable as e:
        if "no email configured" in e.reason:
            return (
                "To find open access PDFs, add your email to .env:\n\n"
                "  UNPAYWALL_EMAIL=you@example.com\n\n"
                "No signup and no API key are needed. Unpaywall just needs an email "
                "for contact purposes. All other Scholark tools work without this."
            )
        return f"Could not check open access for DOI '{normalized}'. {e.reason}"


@mcp.tool()
@logged
async def index_local_pdfs() -> str:
    """Index (or re-index) the user's local PDF folder for full-text search.

    search_local_pdfs already indexes incrementally before every search, so
    this tool isn't required for search to work. Use it for an explicit
    warm-up before the first search, or when the user wants the detailed
    per-file stats (new/updated/unchanged/removed, resolved/unresolved/
    pending/skipped counts) without also running a query. Incremental: only
    new or changed files are processed. Each PDF is resolved to a DOI where
    possible (printed DOI, arXiv ID, or Crossref title lookup) so search
    results stay citable.
    """
    folder = _pdf_dir()
    if not folder:
        return _NO_FOLDER_MSG

    stats = await index_folder(folder, _get_library())
    if "error" in stats:
        return f"Could not index: {stats['error']}\nCheck SCHOLARK_PDF_DIR in your .env."

    lines = [
        f"Indexed {folder}:",
        f"  {stats['new']} new, {stats['updated']} updated, "
        f"{stats['unchanged']} unchanged, {stats['removed']} removed",
        f"  {stats['resolved']} newly resolved to DOIs",
    ]
    if stats["unresolved"]:
        lines.append(
            f"  {len(stats['unresolved'])} unresolved (no DOI found): "
            + ", ".join(stats["unresolved"][:10])
        )
        lines.append("  Use resolve_local_pdf to attach a DOI manually.")
    if stats["pending"]:
        lines.append(
            f"  {len(stats['pending'])} pending (Crossref unavailable, will retry): "
            + ", ".join(stats["pending"][:10])
        )
    if stats["skipped"]:
        lines.append(
            f"  {len(stats['skipped'])} skipped (no text layer or unreadable, OCR "
            "not supported): " + ", ".join(stats["skipped"][:10])
        )
    for name, doi in stats["retracted"]:
        lines.append(
            f"\n⚠ RETRACTION ALERT: {name} (DOI {doi}) is marked RETRACTED by "
            "OpenAlex. Do not cite it as valid evidence."
        )
    lines.append("\n[Source: Local library]")
    return "\n".join(lines)


@mcp.tool()
@logged
async def enable_semantic_search() -> str:
    """Install fastembed and embed the local library for semantic search.

    Use when the user wants better local PDF search (finds paraphrases
    as well as exact keywords). Downloads ~100MB on first use; installs to
    ~/.cache/scholark-1/libs, outside the main environment. This is a
    one-time setup. After this call, searches embed newly indexed PDFs
    automatically, so there's no need to run it again.
    """
    if lib_semantic.semantic_available():
        installed = True
        msg = "fastembed already installed."
    else:
        installed, msg = lib_semantic.install_fastembed()
    if not installed:
        return f"Could not enable semantic search. {msg}"

    lib = _get_library()
    if lib.chunk_count() == 0:
        return f"{msg}\nThe index is empty; index_local_pdfs or any search will fill it."
    embedded = _embed_missing_chunks(lib)
    return (
        f"{msg}\nEmbedded {embedded} chunk(s) ({lib.vector_count()} total vectors). "
        "search_local_pdfs now uses hybrid keyword + semantic ranking, and future "
        "searches embed newly indexed PDFs automatically.\n\n[Source: Local library]"
    )


@mcp.tool()
@logged
async def search_local_pdfs(query: str, limit: int = 8) -> str:
    """Search the full text of the user's local PDF library.

    Use when the user asks about papers they have on disk, their own PDF
    collection, or wants passages from papers they already downloaded.
    The index is kept in sync automatically before each search. Returns
    matching text chunks with page numbers and, where resolved, the DOI.
    Synthesis is the caller's job.

    Args:
        query: Search terms (keyword-oriented; try reformulations on a miss)
        limit: Max chunks to return (default 8)
    """
    folder = _pdf_dir()
    if not folder:
        return _NO_FOLDER_MSG

    lib = _get_library()

    # Keep the index in sync automatically; a failure must never block search.
    prefix_lines: list[str] = []
    try:
        stats = await index_folder(folder, lib)
        if "error" in stats:
            prefix_lines.append(
                f"Auto-index failed ({stats['error']}); searching the existing index."
            )
        else:
            changed = stats["new"] + stats["updated"] + stats["removed"]
            if changed:
                prefix_lines.append(
                    f"(Auto-indexed first: {stats['new']} new, {stats['updated']} "
                    f"updated, {stats['removed']} removed.)"
                )
                if stats["unresolved"]:
                    prefix_lines.append(
                        "New unresolved files (no DOI found): "
                        + ", ".join(stats["unresolved"][:10])
                        + ". Use resolve_local_pdf to attach DOIs."
                    )
            for fname, doi in stats["retracted"]:
                prefix_lines.append(
                    f"⚠ RETRACTION ALERT: {fname} (DOI {doi}) is marked RETRACTED "
                    "by OpenAlex. Do not cite it as valid evidence."
                )
    except Exception as e:
        prefix_lines.append(f"Auto-index failed ({e}); searching the existing index.")

    # Auto-embed is a best-effort add-on to keyword search, not a prerequisite
    # for it; a failure here must be labeled distinctly from an indexing failure.
    if lib_semantic.semantic_available():
        try:
            _embed_missing_chunks(lib)
        except Exception as e:
            prefix_lines.append(f"Auto-embed failed ({e}); keyword search unaffected.")

    def _with_prefix(text: str) -> str:
        return ("\n".join(prefix_lines) + "\n\n" + text) if prefix_lines else text

    if lib.chunk_count() == 0:
        return _with_prefix(f"No searchable PDFs in the index for {folder}.")

    rows = lib.search_chunks(query, limit=max(limit, 30))
    semantic_on = lib_semantic.semantic_available() and lib.vector_count() > 0
    if not rows:
        return _with_prefix(f"No local matches for '{query}'. Try different keywords.")
    if semantic_on:
        rows = lib_semantic.hybrid_rerank(rows, query, lib, limit=limit)
    else:
        rows = rows[:limit]

    sections = []
    for row in rows:
        name = os.path.basename(row["path"])
        header = f"[Source: Local library, {name}, p. {row['page']}]"
        if row["doi"]:
            ident = f"DOI: {row['doi']}"
            if row["title"]:
                ident += f" | {row['title']}"
            if row["year"]:
                ident += f" ({row['year']})"
        else:
            ident = "⚠ unresolved identity. Cite by filename only, or use resolve_local_pdf"
        sections.append(f"{header}\n{ident}\n---\n{row['text']}")

    mode = "hybrid keyword + semantic" if semantic_on else "BM25 keyword"
    note = (
        f"---\nNote: Local library results ({mode} search). Chunks are "
        "excerpts; verify context in the full PDF. Use doi_to_bibtex for "
        "citation entries of resolved papers."
    )
    if not semantic_on:
        note += (
            "\nTip: enable_semantic_search adds meaning-based matching "
            "(one-time ~100MB install)."
        )
    sections.append(note)
    body = "\n\n".join(sections)
    return _with_prefix(body)


@mcp.tool()
@logged
async def resolve_local_pdf(filename: str, doi: str) -> str:
    """Manually attach a DOI to an unresolved local PDF.

    Use when index_local_pdfs reported a file as unresolved and the user
    (or you, after finding the paper via search_papers) knows its DOI.
    After this, the file's search results carry full citation info.

    Args:
        filename: The PDF filename as reported by index_local_pdfs
        doi: The paper's DOI (bare, URL, or doi: prefixed)
    """
    folder = _pdf_dir()
    if not folder:
        return _NO_FOLDER_MSG

    normalized = crossref.normalize_doi(doi)
    if not re.match(r"^10\.\d{4,}/", normalized):
        return f"'{doi}' does not look like a valid DOI (expected 10.xxxx/...)."

    lib = _get_library()
    expanded_folder = os.path.expanduser(folder)
    path = os.path.join(expanded_folder, filename)
    doc = lib.get_document_by_path(path)
    if doc is None:
        matches = lib.find_documents_by_basename(filename)
        if len(matches) == 1:
            doc = matches[0]
            path = doc["path"]
        elif len(matches) > 1:
            rels = sorted(
                os.path.relpath(m["path"], expanded_folder) for m in matches
            )
            return (
                f"Multiple indexed files are named '{filename}':\n  "
                + "\n  ".join(rels)
                + "\n\nUse the more specific relative path, as reported by "
                "index_local_pdfs."
            )
        else:
            return (
                f"'{filename}' is not in the index. Run index_local_pdfs first, "
                "and use the filename exactly as it was reported there."
            )

    # Verify the DOI exists and pull title/year for the index
    title, year = None, None
    verification = ""
    try:
        details = await crossref.get_paper_details(normalized)
        first_line = details.splitlines()[0].strip("* ")
        title = first_line or None
        year_match = re.search(r"Year: (\d{4})", details)
        year = int(year_match.group(1)) if year_match else None
        verification = f"\n\nVerified metadata:\n{details}"
    except SourceUnavailable:
        verification = (
            "\n\nCould not verify this DOI with Crossref right now; attached "
            "as-is. Double-check it is correct."
        )

    lib.set_document_doi(path, normalized, title, year)
    retraction = await _retraction_note(normalized)

    result = (
        f"Attached DOI {normalized} to {filename}. Its search results now "
        f"carry citation info; use doi_to_bibtex for the BibTeX entry."
        f"{verification}\n\n{retraction}\n\n[Source: Local library]"
    )
    return result


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
