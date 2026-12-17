"""The offline demo must be complete: every lookup the built-in examples make is recorded."""

from receipts.examples import EXAMPLES
from receipts.http import Fetcher, FixtureTransport
from receipts.pipeline import Auditor
from receipts.server import DEMO_FIXTURE


async def test_every_example_request_is_in_the_fixture():
    transport = FixtureTransport.from_file(DEMO_FIXTURE)
    auditor = Auditor(Fetcher(transport=transport, retries=0))
    for example in EXAMPLES:
        report = await auditor.run(example["text"])
        assert not any(r.source_unavailable for r in report.claims), example["id"]
    missing = [r for r in transport.requests if r not in transport.responses]
    assert missing == []
