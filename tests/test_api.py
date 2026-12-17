import json

import httpx
import pytest
from fastapi.testclient import TestClient

from receipts.examples import get_example
from receipts.judges import HeuristicJudge
from receipts.server import Settings, create_app


def offline_transport() -> httpx.MockTransport:
    def handler(request):
        raise httpx.ConnectError("tests never use the network")

    return httpx.MockTransport(handler)


@pytest.fixture
def client():
    settings = Settings(
        cache_path=":memory:", judge=HeuristicJudge(), live_transport=offline_transport(), live_retries=0
    )
    with TestClient(create_app(settings)) as c:
        yield c


def test_health_and_examples(client):
    health = client.get("/api/health").json()
    assert health["status"] == "ok" and health["judge"] == "heuristic"
    examples = client.get("/api/examples").json()
    assert {e["id"] for e in examples} == {"space-race", "ml-history", "geography"}


def test_index_and_static_assets(client):
    page = client.get("/")
    assert page.status_code == 200 and "Receipts" in page.text
    assert client.get("/static/app.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200


def test_demo_example_end_to_end(client):
    """The flagship demo: a wrong date and a fabricated citation, from recorded sources."""
    text = get_example("space-race")["text"]
    report = client.post("/api/audit", json={"text": text, "sources": "demo"}).json()

    contradicted = [c for c in report["claims"] if c["verdict"] == "contradicted"]
    assert [c["claim"]["text"] for c in contradicted] == ["Apollo 11 landed on the Moon in 1968"]
    assert "1969" in contradicted[0]["reason"]
    assert contradicted[0]["evidence"]["source_url"].startswith("https://en.wikipedia.org/wiki/Apollo_11")
    statuses = {c["citation"]["authors"][0]: c["status"] for c in report["citations"]}
    assert statuses == {"Kessler": "real", "Hartmann": "fabricated"}
    assert report["counts"]["supported"] >= 3
    assert 0 < report["trust_score"] < 80


def test_mismatched_citation_example(client):
    report = client.post("/api/audit", json={"text": get_example("ml-history")["text"], "sources": "demo"}).json()
    statuses = {c["citation"]["authors"][0]: c["status"] for c in report["citations"]}
    assert statuses == {"Vaswani": "real", "Devlin": "mismatched", "LeCun": "real"}


def test_stream_endpoint_emits_sse(client):
    text = get_example("geography")["text"]
    with client.stream("POST", "/api/audit/stream", json={"text": text, "sources": "demo"}) as res:
        assert res.headers["content-type"].startswith("text/event-stream")
        body = "".join(res.iter_text())
    events = [json.loads(line[5:]) for line in body.splitlines() if line.startswith("data:")]
    assert events[0]["type"] == "start" and events[-1]["type"] == "done"
    assert events[-1]["report"]["counts"]["contradicted"] == 0


def test_live_mode_without_network_degrades(client):
    report = client.post("/api/audit", json={"text": "Apollo 11 landed on the Moon in 1969."}).json()
    (claim,) = report["claims"]
    assert claim["verdict"] == "unverifiable" and claim["source_unavailable"] is True


@pytest.mark.parametrize("payload", [{"text": ""}, {"text": "x" * 20_001}, {"text": "ok", "sources": "other"}])
def test_validation(client, payload):
    assert client.post("/api/audit", json=payload).status_code == 422


def test_offline_flag_forces_demo_sources():
    settings = Settings(cache_path=":memory:", judge=HeuristicJudge(), offline=True, live_transport=offline_transport())
    with TestClient(create_app(settings)) as c:
        text = get_example("space-race")["text"]
        report = c.post("/api/audit", json={"text": text, "sources": "live"}).json()
    assert report["sources"] == "demo"
    assert report["counts"]["contradicted"] == 1
