from receipts.citations import find_citations
from receipts.models import CitationKind


def test_doi_with_prefix_is_detected_and_cleaned():
    text = "See doi:10.1038/nature14539. Also https://doi.org/10.1145/3065386, for context."
    cites = find_citations(text)
    assert [c.doi for c in cites] == ["10.1038/nature14539", "10.1145/3065386"]
    assert cites[0].raw == "doi:10.1038/nature14539"
    assert text[cites[1].span.start : cites[1].span.end] == "https://doi.org/10.1145/3065386"


def test_narrative_author_year_with_quoted_title():
    text = 'As shown by Vaswani et al. (2017), "Attention Is All You Need", transformers scale.'
    (c,) = find_citations(text)
    assert c.kind is CitationKind.AUTHOR_YEAR
    assert c.authors == ["Vaswani"]
    assert c.year == 2017
    assert c.title == "Attention Is All You Need"


def test_reference_list_style_with_initials_and_plain_title():
    text = "Smith, J. & Patel, R. (2019). Neural correlates of trust in machines. Journal of AI, 3(2)."
    (c,) = find_citations(text)
    assert c.authors == ["Smith", "Patel"]
    assert c.title == "Neural correlates of trust in machines"


def test_parenthetical_citation():
    (c,) = find_citations("Transformers dominate NLP (Devlin et al., 2019).")
    assert c.authors == ["Devlin"]
    assert c.year == 2019
    assert c.title is None


def test_place_and_year_is_not_a_citation():
    assert find_citations("The Olympics were held in Paris (2024) with great success.") == []


def test_doi_attaches_only_to_the_nearby_reference():
    text = (
        'Kessler and Cour-Palais (1978), "Collision frequency of artificial satellites", described it. '
        'Later Hartmann & Okafor (2019), "Orbital debris cascades revisited", doi:10.9999/x.1, disagreed.'
    )
    first, second = find_citations(text)
    assert first.doi is None
    assert second.doi == "10.9999/x.1"


def test_plain_urls_are_detected_without_trailing_punctuation():
    (c,) = find_citations("Read more at https://example.org/report.")
    assert c.kind is CitationKind.URL
    assert c.url == "https://example.org/report"
