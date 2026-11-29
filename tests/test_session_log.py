import inspect
from datetime import datetime

import pytest

import server
import session_log
from server import build_instructions

NOW = datetime(2026, 11, 30, 14, 31, 7)


def _log_path(tmp_path):
    return tmp_path / ".scholark-1" / "session-log.md"


def test_write_entry_formats_args_and_unique_dois(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLARK_PROJECT_DIR", str(tmp_path))
    session_log.write_entry(
        "search_papers",
        {"query": "trust in AI", "limit": 5},
        "DOI: 10.1145/ABC.1\n DOI: 10.1145/abc.1. DOI: 10.2000/x;",
        now=NOW,
    )
    assert _log_path(tmp_path).read_text() == (
        '2026-11-30 14:31:07 | search_papers | query="trust in AI", limit="5"; '
        "DOIs: 10.1145/abc.1, 10.2000/x\n"
    )


def test_write_entry_without_dois_ends_after_args(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLARK_PROJECT_DIR", str(tmp_path))
    session_log.write_entry("doi_to_bibtex", {"doi": "x"}, "No results.", now=NOW)
    assert _log_path(tmp_path).read_text() == (
        '2026-11-30 14:31:07 | doi_to_bibtex | doi="x"\n'
    )


def test_long_values_are_cut_and_newlines_flattened(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLARK_PROJECT_DIR", str(tmp_path))
    session_log.write_entry("search_papers", {"query": "a\nb" + "c" * 200}, "", now=NOW)
    line = _log_path(tmp_path).read_text()
    value = line.split('query="', 1)[1].rsplit('"', 1)[0]
    assert len(value) == 120
    assert value.startswith("a bccc")
    assert line.count("\n") == 1


def test_list_argument_is_formatted_with_str(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLARK_PROJECT_DIR", str(tmp_path))
    session_log.write_entry("fetch_papers_details", {"paper_ids": ["a", "b"]}, "", now=NOW)
    assert "paper_ids=\"['a', 'b']\"" in _log_path(tmp_path).read_text()


def test_gitignore_gains_entry_once(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLARK_PROJECT_DIR", str(tmp_path))
    gitignore = tmp_path / ".gitignore"
    gitignore.write_text("node_modules/\n")
    session_log.write_entry("search_papers", {"query": "q"}, "", now=NOW)
    session_log.write_entry("search_papers", {"query": "q"}, "", now=NOW)
    assert gitignore.read_text() == "node_modules/\n\n# added by scholark-1\n.scholark-1/\n"


def test_gitignore_already_listing_folder_is_left_alone(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLARK_PROJECT_DIR", str(tmp_path))
    gitignore = tmp_path / ".gitignore"
    gitignore.write_text(".scholark-1\n")
    session_log.write_entry("search_papers", {"query": "q"}, "", now=NOW)
    assert gitignore.read_text() == ".scholark-1\n"


def test_no_gitignore_is_not_created(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLARK_PROJECT_DIR", str(tmp_path))
    session_log.write_entry("search_papers", {"query": "q"}, "", now=NOW)
    assert not (tmp_path / ".gitignore").exists()


def test_unset_variable_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert session_log.project_dir() is None
    session_log.write_entry("search_papers", {"query": "q"}, "", now=NOW)
    assert list(tmp_path.iterdir()) == []


def test_missing_folder_writes_nothing(tmp_path, monkeypatch):
    missing = tmp_path / "nope"
    monkeypatch.setenv("SCHOLARK_PROJECT_DIR", str(missing))
    assert session_log.project_dir() is None
    session_log.write_entry("search_papers", {"query": "q"}, "", now=NOW)
    assert not missing.exists()
    assert list(tmp_path.iterdir()) == []


def test_fifty_entries_give_fifty_lines(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLARK_PROJECT_DIR", str(tmp_path))
    for i in range(50):
        session_log.write_entry("search_papers", {"query": f"q{i}"}, "", now=NOW)
    assert len(_log_path(tmp_path).read_text().splitlines()) == 50


@pytest.mark.asyncio
async def test_logged_writes_bound_arguments_and_result(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLARK_PROJECT_DIR", str(tmp_path))

    @session_log.logged
    async def tool(query: str, limit: int = 5) -> str:
        return "DOI: 10.1000/xyz"

    assert await tool("hello") == "DOI: 10.1000/xyz"
    line = _log_path(tmp_path).read_text()
    assert '| tool | query="hello", limit="5"; DOIs: 10.1000/xyz\n' in line


@pytest.mark.asyncio
async def test_logged_passes_exceptions_through_unlogged(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLARK_PROJECT_DIR", str(tmp_path))

    @session_log.logged
    async def tool(query: str) -> str:
        raise ValueError("boom")

    with pytest.raises(ValueError):
        await tool("hello")
    assert not _log_path(tmp_path).exists()


def test_tool_signature_survives_decorators():
    params = inspect.signature(server.search_papers).parameters
    assert "query" in params and "limit" in params


def test_build_instructions_variants():
    assert "Never write to that file" in build_instructions(True)
    assert "append one line" not in build_instructions(True)
    assert "append one line" in build_instructions(False)
    assert "Never write to that file" not in build_instructions(False)
