import httpx

from receipts.http import Fetcher
from receipts.models import CitationStatus, Verdict
from receipts.pipeline import Auditor

TEXT = (
    "Sure, here is the answer. Apollo 11 landed on the Moon in 1968. "
    "The Hubble Space Telescope was launched in 1990. "
    'A key paper is Hartmann & Okafor (2019), "Orbital debris cascades after the Apollo era", doi:10.9999/fake.1.'
)


def mock_sources(router):
    router.wiki(
        "Apollo",
        (
            "Apollo 11",
            "Apollo 11 (July 16-24, 1969) was the American spaceflight that first landed humans on the Moon.",
        ),
    )
    router.wiki(
        "Hubble",
        (
            "Hubble Space Telescope",
            "The Hubble Space Telescope is a space telescope that was launched into orbit in 1990.",
        ),
    )
    return router


async def test_end_to_end_with_mocked_sources(router):
    auditor = Auditor(Fetcher(transport=mock_sources(router).transport, backoff=0))
    report = await auditor.run(TEXT)

    verdicts = {r.claim.text: r.verdict for r in report.claims}
    assert verdicts["Apollo 11 landed on the Moon in 1968."] is Verdict.CONTRADICTED
    assert verdicts["The Hubble Space Telescope was launched in 1990."] is Verdict.SUPPORTED
    assert [c.status for c in report.citations] == [CitationStatus.FABRICATED]
    assert report.counts.contradicted == 1
    assert report.trust_score is not None and report.trust_score < 60
    assert "fabricated" in report.summary


async def test_stream_emits_start_results_done_in_order(router):
    auditor = Auditor(Fetcher(transport=mock_sources(router).transport, backoff=0))
    events = [e async for e in auditor.stream(TEXT)]
    assert events[0]["type"] == "start"
    assert events[-1]["type"] == "done"
    middle = {e["type"] for e in events[1:-1]}
    assert middle == {"claim", "citation"}
    assert len(events) == 2 + len(events[0]["claims"]) + len(events[0]["citations"])


async def test_network_down_degrades_gracefully():
    def offline(request):
        raise httpx.ConnectError("no route to host")

    report = await Auditor(Fetcher(transport=httpx.MockTransport(offline), backoff=0)).run(TEXT)
    assert report.claims, "claims are still extracted"
    assert all(r.verdict is Verdict.UNVERIFIABLE and r.source_unavailable for r in report.claims)
    assert all("Source unavailable" in r.reason for r in report.claims)
    assert report.citations[0].status is CitationStatus.UNVERIFIABLE


async def test_text_without_claims():
    report = await Auditor(Fetcher(transport=httpx.MockTransport(lambda r: httpx.Response(500)))).run(
        "I think so. Maybe later?"
    )
    assert report.claims == [] and report.trust_score is None
    assert report.grade == "Nothing to check"
