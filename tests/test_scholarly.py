import httpx

from receipts.citations import find_citations
from receipts.models import CitationStatus
from receipts.sources.scholarly import verify_citation
from tests.conftest import crossref_work, openalex_work


def is_crossref_doi(doi):
    return lambda r: r.url.host == "api.crossref.org" and r.url.path.endswith(doi)


def is_openalex_doi(doi):
    return lambda r: r.url.host == "api.openalex.org" and doi in r.url.path


def is_search(host):
    return lambda r: r.url.host == host and r.url.path == "/works"


async def test_real_doi(router, make_fetcher):
    router.json(
        is_crossref_doi("nature14539"),
        {"message": crossref_work("Deep learning", 2015, ["LeCun", "Bengio", "Hinton"], "10.1038/nature14539")},
    )
    (c,) = find_citations("LeCun, Bengio & Hinton (2015), Nature: doi:10.1038/nature14539.")
    result = await verify_citation(make_fetcher(router), c)
    assert result.status is CitationStatus.REAL
    assert result.match.title == "Deep learning"


async def test_unknown_doi_is_fabricated(router, make_fetcher):
    (c,) = find_citations("doi:10.9999/does.not.exist")
    result = await verify_citation(make_fetcher(router), c)
    assert result.status is CitationStatus.FABRICATED


async def test_real_doi_with_wrong_year_is_mismatched(router, make_fetcher):
    router.json(
        is_crossref_doi("nature14539"),
        {"message": crossref_work("Deep learning", 2015, ["LeCun"], "10.1038/nature14539")},
    )
    (c,) = find_citations("LeCun et al. (2012) showed it: doi:10.1038/nature14539")
    result = await verify_citation(make_fetcher(router), c)
    assert result.status is CitationStatus.MISMATCHED
    assert any("2012" in m for m in result.mismatches)


async def test_title_found_with_wrong_year_is_mismatched(router, make_fetcher):
    title = "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding"
    router.json(is_search("api.crossref.org"), {"message": {"items": [crossref_work(title, 2019, ["Devlin"], "x")]}})
    router.json(is_search("api.openalex.org"), {"results": [openalex_work(title, 2018, ["Jacob Devlin"], None)]})
    (c,) = find_citations(f'Devlin et al. (2016), "{title}".')
    result = await verify_citation(make_fetcher(router), c)
    assert result.status is CitationStatus.MISMATCHED
    assert "2016" in result.mismatches[0]


async def test_title_found_and_consistent_is_real(router, make_fetcher):
    title = "Attention Is All You Need"
    router.json(is_search("api.openalex.org"), {"results": [openalex_work(title, 2017, ["Ashish Vaswani"], None)]})
    (c,) = find_citations(f'Vaswani et al. (2017), "{title}".')
    result = await verify_citation(make_fetcher(router), c)
    assert result.status is CitationStatus.REAL


async def test_unknown_title_is_fabricated(router, make_fetcher):
    router.json(
        is_search("api.openalex.org"),
        {"results": [openalex_work("A study of something else entirely", 2019, ["Someone"], None)]},
    )
    (c,) = find_citations('Hartmann & Okafor (2019), "Orbital debris cascades after the Apollo era".')
    result = await verify_citation(make_fetcher(router), c)
    assert result.status is CitationStatus.FABRICATED


async def test_indexes_down_is_unverifiable(make_fetcher):
    def down(request):
        raise httpx.ConnectTimeout("timeout")

    (c,) = find_citations('Vaswani et al. (2017), "Attention Is All You Need".')
    result = await verify_citation(make_fetcher(down), c)
    assert result.status is CitationStatus.UNVERIFIABLE
    assert "unavailable" in result.reason.lower()


async def test_author_year_only_is_unverifiable(make_fetcher, router):
    (c,) = find_citations("This is well established (Smith et al., 2019).")
    result = await verify_citation(make_fetcher(router), c)
    assert result.status is CitationStatus.UNVERIFIABLE
    assert router.calls == []


async def test_dead_link_is_fabricated(router, make_fetcher):
    (c,) = find_citations("Source: https://example.org/missing-report")
    result = await verify_citation(make_fetcher(router, retries=0), c)
    assert result.status is CitationStatus.FABRICATED
