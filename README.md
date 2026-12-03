# Scholark-1

**[simohosio.com/scholark-1](https://simohosio.com/scholark-1/)**

Your autonomous research intelligence. Free and open source.

An MCP server that gives your AI agent direct access to real academic papers, real metadata, real BibTeX, and real open access PDFs. No hallucinated references. No copy-pasting from Google Scholar. It just works.

**Zero config to start.** Clone, install, go. All API keys are optional.

## Why Scholark?

Your AI assistant is brilliant at reasoning, but it can't search academic databases. It hallucinates paper titles, invents DOIs, and guesses at citation counts. Scholark fixes that.

- **4 databases searched in parallel**, covering Semantic Scholar, OpenAlex, Crossref, and Europe PMC
- **Deduplicated by DOI**, so the same paper from different sources appears only once
- **Retraction alerts**. Every paper you fetch details for is cross-checked against OpenAlex's retraction flag, so you never unknowingly cite retracted work
- **Preprints labeled**. Results that are preprints say so, because peer-review status matters when you cite
- **Every result cites its source**, so you always know where data came from
- **BibTeX on demand**. Any DOI becomes a BibTeX entry, ready for your .tex file
- **Open access PDFs**. Scholark finds free, legal versions of papers via Unpaywall
- **Citation context**. See the actual sentences where other papers cite a given work
- **No hallucinations**. Every paper, every DOI, every citation count comes from a real API response

## Quick Start

One command, from any project:

```bash
claude mcp add -s project scholark-1 -- uvx --from git+https://github.com/SHosio/scholark-1 scholark-1
```

Or add it manually to your `.mcp.json`:

```json
{
  "mcpServers": {
    "scholark-1": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "git+https://github.com/SHosio/scholark-1", "scholark-1"]
    }
  }
}
```

That's it. Ask your AI assistant to search for papers and it will use Scholark automatically.

## Tools

| Tool | What it does |
|---|---|
| `search_papers` | Search 4 databases in parallel, deduplicated by DOI |
| `fetch_paper_details` | Deep metadata with 4-source fallback chain and a retraction check on every DOI |
| `fetch_papers_details` | The same details for up to 10 papers in one call, returned in input order |
| `search_by_topic` | Topic search with year filtering across 3 databases in parallel, deduplicated by DOI |
| `doi_to_bibtex` | Any DOI to a BibTeX entry, ready for your .bib file |
| `find_open_access` | Find free, legal PDFs via Unpaywall |
| `get_citation_context` | The actual sentences where other papers cite a work |

## Local PDF library

Point Scholark at a folder of PDFs on disk and it indexes, searches, and cites them alongside the online databases.

Set `SCHOLARK_PDF_DIR` in your `.env`:

```
SCHOLARK_PDF_DIR=~/Documents/pdf-dump
```

Then just ask your AI to search it:

```
"What do my local PDFs say about transformer attention?"
```

`search_local_pdfs` auto-indexes the folder first, incrementally, so new, changed, or removed files are picked up before every search without a separate step. For each PDF, it tries to resolve it to a DOI using a printed DOI found in the text, an arXiv ID, or, as a last resort, a Crossref title lookup that only accepts matches above a 0.9 similarity threshold. It never guesses a DOI it can't verify, and any newly resolved DOI is checked against OpenAlex's retraction flag on the spot. When the auto-index run finds changes, the search result opens with a one-line summary of what changed and any retraction alerts.

Running `index_local_pdfs` yourself is optional. It's useful for an explicit warm-up before your first search, or when you want the detailed per-file stats without also running a query.

Most files end up resolved or unresolved. Two more outcomes are possible, and `index_local_pdfs` reports counts for all four. When `search_local_pdfs` auto-indexes changes, its one-line summary covers new, updated, and removed files, plus any newly unresolved filenames and retraction alerts.

- **Resolved**. The PDF has a verified DOI. Its search results carry full citation info, and `doi_to_bibtex` works on it directly.
- **Unresolved**. No DOI could be verified. The file stays searchable, always labeled "unresolved identity," and should be cited by filename only. Use `resolve_local_pdf` to attach a DOI once you know it.
- **Pending**. The Crossref title lookup needed to verify a match failed, usually because Crossref was unavailable at index time. These files are retried automatically on the next index run, whether that's `index_local_pdfs` or the auto-index inside `search_local_pdfs`.
- **Skipped**. The PDF has no text layer or could not be read (for example, it's encrypted or scanned). Skipped files stay out of the search index; OCR is not supported.

| Tool | What it does |
|---|---|
| `index_local_pdfs` | Index or re-index the configured folder, incrementally (optional, search auto-indexes) |
| `search_local_pdfs` | Full-text search across your local PDFs, auto-indexing changes first |
| `resolve_local_pdf` | Manually attach a DOI to an unresolved file |
| `enable_semantic_search` | Add meaning-based (semantic) search on top of keyword search, one time |

Semantic search is opt-in. By default, `search_local_pdfs` uses BM25 keyword search. Run `enable_semantic_search` once to install fastembed (about 100MB on first use, installed outside the main environment so it never becomes a hard dependency) and embed your current library for hybrid keyword plus semantic ranking. That setup only needs to happen once. After it's on, every search embeds any newly indexed PDFs automatically, so there's no need to re-run it. Chunks that haven't been embedded yet still show up in results, ranked on BM25 alone until they're embedded.

Results are spread across papers. A single paper contributes at most two passages, and the second has to come from a different part of the paper, so a paper with several strong passages can't fill the whole result window and hide everything else. When too few papers match to fill the window that way, the remaining slots fall back to the next best passages, so a small library still returns a full set of results.

Once a local PDF library is in use, `search_papers` and `fetch_paper_details` mark any DOI you already hold on disk with a note that full text is available on this machine, so you know when you don't need to go hunting for a PDF online.

## Configuration

All configuration is optional. Without any config, 6 of 11 tools work immediately. The local-library tools need `SCHOLARK_PDF_DIR`, and `find_open_access` needs an email. Everything else works with zero config.

| Variable | Required? | What it does | How to get it |
|---|---|---|---|
| `SCHOLARK_CONTACT_EMAIL` | No, but recommended | One email for the Crossref polite pool and Unpaywall. Fewer rate limits, and it unlocks `find_open_access` | Just your email |
| `SEMANTIC_SCHOLAR_API_KEY` | No | Higher rate limits | [Free key](https://www.semanticscholar.org/product/api#api-key) |
| `OPENALEX_API_KEY` | No, but recommended for heavy use | Ten times the daily OpenAlex budget (about 100 searches a day without a key, about 1,000 with one) | [Free key](https://openalex.org/settings/api-key) |
| `CROSSREF_MAILTO`, `UNPAYWALL_EMAIL` | No | Per-service overrides; each falls back to `SCHOLARK_CONTACT_EMAIL` | Just your email |
| `SCHOLARK_PDF_DIR` | No | Folder of PDFs to index and search locally; unlocks `index_local_pdfs`, `search_local_pdfs`, `resolve_local_pdf`, `enable_semantic_search` | A path to a folder of PDFs on your machine |
| `SCHOLARK_PROJECT_DIR` | No | Project folder where the server writes its session log (see below) | The path to your paper's folder |

Pass env vars with `-e` when installing:

```bash
claude mcp add -s project scholark-1 \
  -e UNPAYWALL_EMAIL=you@example.com \
  -- uvx --from git+https://github.com/SHosio/scholark-1 scholark-1
```

Or if you prefer a local clone (gives you a `.env` file for configuration):

```bash
git clone https://github.com/SHosio/scholark-1.git
cd scholark-1
uv sync
cp .env.example .env  # edit with your email/keys
claude mcp add -s project scholark-1 -- uv run --project /path/to/scholark-1 scholark-1
```

**Without any config:** `search_papers`, `fetch_paper_details`, `fetch_papers_details`, `search_by_topic`, `doi_to_bibtex`, and `get_citation_context` all work. You get results from Semantic Scholar, OpenAlex, Crossref, and Europe PMC.

**Add one email (`SCHOLARK_CONTACT_EMAIL`):** Unlocks `find_open_access` and puts your requests in the Crossref polite pool. No signup and no API key are needed, just an email address for contact purposes.

**Add a Semantic Scholar API key:** Free to request, gives you a dedicated rate limit instead of sharing the pool.

**Add an OpenAlex API key:** Free, and the key works once you click the activation link OpenAlex emails you. Without a key OpenAlex allows about 100 searches a day per machine, resetting at midnight UTC. When that runs out, searches carry on from the other sources and the output says why OpenAlex is missing. DOI lookups and retraction checks cost nothing.

**Rate limits:** a rate-limited request is retried twice, after 1 and then 2 seconds, before the source is reported as unavailable. Free Semantic Scholar and OpenAlex API keys raise the limits.

**Where files live on your disk:** everything Scholark-1 stores sits under `~/.cache/scholark-1/` in your home directory (all platforms). `papers.db` holds cached API lookups, `library.db` holds the local PDF index if you use one, and `libs/` appears only if you enable semantic search (the ~100MB embedding model lives there, and it survives updates and reinstalls). Delete the folder any time; caches rebuild and the PDF index recreates itself on the next search, though semantic search would need one more `enable_semantic_search` run.

## Session log

Scholark can keep a log of every tool call in your project, as a record of what was searched and returned while you wrote the paper. Set `SCHOLARK_PROJECT_DIR` to your paper's folder in `.mcp.json`, and the server writes the log itself:

```json
"scholark-1": {
  "command": "uv",
  "args": ["run", "--directory", "/path/to/scholark-1", "scholark-1"],
  "env": { "SCHOLARK_PROJECT_DIR": "/path/to/your/paper" }
}
```

Each call appends one line to `.scholark-1/session-log.md` in that folder, in this format:

```
YYYY-MM-DD HH:MM:SS | tool | arguments; DOIs: ...
```

The DOIs part lists the DOIs the result returned and is left out when there are none. When the server creates the `.scholark-1/` folder, it adds that folder to the project's existing `.gitignore`. A failed log write never breaks a tool call.

Without `SCHOLARK_PROJECT_DIR`, the server asks the AI assistant to write the log line after each call, as earlier versions did.

## How to Use

The straightforward way is to ask your AI to find papers:

```
"Find recent papers on retrieval-augmented generation"
"Get the BibTeX for 10.1145/3491102.3517582"
"Search for work on LLM hallucination detection from 2023-2025"
```

But agentic tools aren't fixed API calls. The real power comes from combining Scholark with what the LLM already does well, which is reading your work and reasoning about it. Try this:

**Blind spot analysis:** Point your AI at your .tex file and ask it to identify gaps in your literature, search for papers that fill those gaps, and generate a `studyplan.html` with clickable DOI links and reasoning for each suggestion.

```
"Read my paper.tex, identify 3 blind spots in the literature,
use Scholark to find papers that address them, and generate
a studyplan.html with clickable links and notes on how each
paper relates to what's missing"
```

The AI reads your argument, spots what's thin, searches real databases instead of hallucinating references, and gives you a browsable reading plan. Each component does what it's best at.

## Works With

- **Claude Code**, spawned via MCP stdio transport
- **Claude Desktop**, same MCP registration
- **Cursor, Windsurf**, or any MCP-compatible AI editor
- **Any MCP client**, through the standard protocol, no vendor lock-in

## Tips

**Allow Scholark tools automatically.** By default, Claude Code asks permission every time an MCP tool runs. To skip the prompts for Scholark, add the tools to your project's allowlist in `.claude/settings.local.json`:

```json
{
  "permissions": {
    "allow": [
      "mcp__scholark-1__search_papers",
      "mcp__scholark-1__fetch_paper_details",
      "mcp__scholark-1__fetch_papers_details",
      "mcp__scholark-1__search_by_topic",
      "mcp__scholark-1__doi_to_bibtex",
      "mcp__scholark-1__find_open_access",
      "mcp__scholark-1__get_citation_context",
      "mcp__scholark-1__index_local_pdfs",
      "mcp__scholark-1__search_local_pdfs",
      "mcp__scholark-1__resolve_local_pdf",
      "mcp__scholark-1__enable_semantic_search"
    ]
  }
}
```

You can also allow `WebFetch` and `WebSearch` if you want the AI to follow DOI links and find full-text PDFs without asking. **Know what you're allowing.** `WebFetch` lets the agent read any URL, and `WebSearch` lets it query the open web. These are built-in Claude Code tools that sit outside Scholark. Add them only if you're comfortable with that scope.

## How It Works

Scholark searches multiple academic databases and combines results intelligently:

- **Search** queries all 4 sources in parallel via `asyncio.gather`; topic search queries the 3 year-capable sources in parallel
- **Deduplication** removes duplicate papers across sources by DOI (first source wins)
- **Retraction check**. Every `fetch_paper_details` call cross-checks the DOI against OpenAlex's retraction flag, fresh on every call (never cached), and search results carry a RETRACTED marker when OpenAlex flags them
- **Fallback**. If one source is down, the others still work. Errors are reported, never hidden.
- **Retry**. A rate-limited request is retried twice, after 1 and 2 seconds, before its source counts as unavailable
- **Caching**. Paper details and BibTeX entries are cached in SQLite with TTL (30-day details, 90-day BibTeX)
- **Attribution**. Every result includes `[Source: ...]` so you know where it came from
- **Metadata integrity**. Tool instructions tell the AI to use returned author names, titles, and dates exactly as-is, never substituting from its training data

## Credits & Data Sources

Scholark queries the following services. All data is retrieved in real time. Scholark does not redistribute or repackage any data.

- **[Semantic Scholar](https://www.semanticscholar.org/)** by Allen Institute for AI. Paper metadata, abstracts, TL;DRs, citation counts, citation contexts. [API License](https://www.semanticscholar.org/product/api/license).
- **[OpenAlex](https://openalex.org/)**. Open scholarly metadata. [CC0](https://creativecommons.org/publicdomain/zero/1.0/).
- **[Crossref](https://www.crossref.org/)**. DOI metadata and BibTeX.
- **[Europe PMC](https://europepmc.org/)**. PubMed, PMC, and preprint metadata.
- **[Unpaywall](https://unpaywall.org/)**. Open access PDF locations.

## Built By

[Professor Simo Hosio](https://simohosio.com)

Too busy to learn tools like this? You might be doing academia wrong. Check out the [PhD Power Trio Framework](https://edgeacademia.com/powertrio), a better way to PhD.

## License

MIT

## Development

```bash
uv run pytest              # Run all tests
uv run pytest tests/test_file.py::test_name -v  # Run a single test
```
