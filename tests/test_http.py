import httpx
import pytest

from receipts.cache import HttpCache
from receipts.http import Fetcher, FixtureTransport, RecordingTransport


async def test_cache_hit_skips_the_network():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"ok": True})

    fetcher = Fetcher(cache=HttpCache(), transport=httpx.MockTransport(handler))
    first = await fetcher.get_json("https://api.example.org/x", {"q": "a"})
    second = await fetcher.get_json("https://api.example.org/x", {"q": "a"})
    assert first.ok and second.ok and second.from_cache
    assert len(calls) == 1


async def test_network_error_is_reported_not_raised(make_fetcher):
    def handler(request):
        raise httpx.ConnectError("offline")

    result = await make_fetcher(handler).get_json("https://api.example.org/x")
    assert result.unavailable
    assert "network error" in result.error


async def test_rate_limit_is_retried(make_fetcher):
    responses = iter([httpx.Response(429), httpx.Response(200, json={"n": 1})])
    result = await make_fetcher(lambda r: next(responses), retries=2).get_json("https://api.example.org/x")
    assert result.ok and result.data == {"n": 1}


async def test_server_errors_are_not_cached(make_fetcher):
    cache = HttpCache()
    result = await make_fetcher(lambda r: httpx.Response(500), cache=cache, retries=0).get_json("https://e.org/x")
    assert result.unavailable
    assert len(cache) == 0


def test_cache_persists_to_sqlite(tmp_path):
    path = tmp_path / "cache" / "http.sqlite"
    HttpCache(path).set("GET https://e.org", 200, "{}")
    assert HttpCache(path).get("GET https://e.org") == (200, "{}")


def test_cache_expires(tmp_path):
    cache = HttpCache(tmp_path / "c.sqlite", ttl=-1)
    cache.set("k", 200, "{}")
    assert cache.get("k") is None


async def test_fixture_transport_replays_and_flags_unknown_urls(tmp_path):
    recorder = RecordingTransport(httpx.MockTransport(lambda r: httpx.Response(200, json={"hello": "world"})))
    rec_fetcher = Fetcher(transport=recorder)
    await rec_fetcher.get_json("https://e.org/a")
    path = tmp_path / "fixture.json.gz"
    recorder.dump(path)

    replay = Fetcher(transport=FixtureTransport.from_file(path), retries=0)
    assert (await replay.get_json("https://e.org/a")).data == {"hello": "world"}
    assert (await replay.get_json("https://e.org/b")).unavailable


@pytest.mark.parametrize(("status", "ok", "not_found"), [(200, True, False), (404, False, True), (503, False, False)])
async def test_head_status_mapping(make_fetcher, status, ok, not_found):
    result = await make_fetcher(lambda r: httpx.Response(status), retries=0).head("https://e.org/page")
    assert result.ok is ok
    assert result.not_found is not_found
