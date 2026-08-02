from library.identify import find_doi_in_text, find_arxiv_id, arxiv_to_doi


def test_find_doi_plain():
    text = "Published in CHI. DOI: 10.1145/3411764.3445536 for reference."
    assert find_doi_in_text(text) == "10.1145/3411764.3445536"


def test_find_doi_in_url():
    text = "available at https://doi.org/10.1000/ABC.123,"
    assert find_doi_in_text(text) == "10.1000/abc.123"


def test_find_doi_strips_trailing_punctuation():
    assert find_doi_in_text("see 10.1234/xyz).") == "10.1234/xyz"


def test_find_doi_none():
    assert find_doi_in_text("no identifiers in this text at all") is None


def test_find_arxiv_id():
    assert find_arxiv_id("Preprint arXiv:2401.12345v2 [cs.HC]") == "2401.12345"


def test_find_arxiv_id_none():
    assert find_arxiv_id("nothing here") is None


def test_arxiv_to_doi():
    assert arxiv_to_doi("2401.12345") == "10.48550/arxiv.2401.12345"


def test_find_doi_glued_following_word():
    text = "https://doi.org/10.1145/3411764.3445536Permission to make digital"
    assert find_doi_in_text(text) == "10.1145/3411764.3445536"


def test_find_doi_glued_allcaps_run():
    assert find_doi_in_text("10.1145/3411764.3445536ACM ISBN 978-1") == "10.1145/3411764.3445536"


def test_find_doi_stops_at_comma():
    assert find_doi_in_text("DOI:10.1109/TVCG.2020.1234567,IEEE") == "10.1109/tvcg.2020.1234567"


def test_find_doi_legit_uppercase_suffix_kept():
    assert find_doi_in_text("see 10.1109/TVCG.2020.1234567 for details") == "10.1109/tvcg.2020.1234567"
