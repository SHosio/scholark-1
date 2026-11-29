import pytest
import pymupdf


@pytest.fixture(autouse=True)
def _hermetic_library_defaults(monkeypatch):
    """Keep tests isolated from any real ~/.cache/scholark-1 state on the
    machine running them. Tests that need semantic search on, or the
    library actually in use, patch these names explicitly inside a `with
    patch(...)` block, which overrides this default for its duration."""
    import server
    monkeypatch.setattr(server.lib_semantic, "semantic_available", lambda: False)
    monkeypatch.setattr(server, "_library_in_use", lambda: False)
    monkeypatch.delenv("SCHOLARK_PROJECT_DIR", raising=False)


@pytest.fixture
def make_pdf(tmp_path):
    """Factory for fixture PDFs. pages is a list of pages; each page is a
    list of (text_line, font_size) tuples. An empty page list entry makes a
    page with no text layer."""
    def _make(filename: str, pages: list) -> str:
        doc = pymupdf.open()
        for page_spec in pages:
            page = doc.new_page()
            y = 72
            for text, size in page_spec:
                page.insert_text((72, y), text, fontsize=size)
                y += size * 1.6
        path = str(tmp_path / filename)
        doc.save(path)
        doc.close()
        return path
    return _make
