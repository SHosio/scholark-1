import pytest
import pymupdf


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
