"""HTTP access for evidence sources: cached, polite, and never raising.

Every call returns a :class:`FetchResult`. Network failures, timeouts and
server errors come back as ``ok=False`` with a reason, so the pipeline can
degrade a claim to *Unverifiable (source unavailable)* instead of crashing.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from .cache import HttpCache

log = logging.getLogger(__name__)

USER_AGENT = "receipts/1.0"
_CACHEABLE = {200, 404}
_RETRYABLE = {429, 502, 503, 504}


@dataclass
class FetchResult:
    status: int
    data: Any = None
    error: str | None = None
    from_cache: bool = False

    @property
    def ok(self) -> bool:
        return self.status == 200 and self.error is None

    @property
    def not_found(self) -> bool:
        return self.status == 404

    @property
    def unavailable(self) -> bool:
        return not self.ok and not self.not_found


def build_url(base: str, params: dict[str, Any] | None = None) -> str:
    if not params:
        return base
    return f"{base}?{urlencode(sorted(params.items()))}"


class Fetcher:
    def __init__(
        self,
        cache: HttpCache | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 8.0,
        retries: int = 2,
        backoff: float = 0.8,
    ) -> None:
        self.cache = cache
        self.retries = retries
        self.backoff = backoff
        self._client = httpx.AsyncClient(
            transport=transport,
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )

    async def get_json(self, base: str, params: dict[str, Any] | None = None) -> FetchResult:
        url = build_url(base, params)
        key = f"GET {url}"
        if self.cache is not None and (hit := self.cache.get(key)) is not None:
            status, body = hit
            return FetchResult(status=status, data=_loads(body), from_cache=True)
        response: httpx.Response | None = None
        for attempt in range(self.retries + 1):
            try:
                response = await self._client.get(url)
            except httpx.HTTPError as exc:
                log.info("fetch failed %s: %s", url, exc)
                return FetchResult(status=0, error=f"network error: {type(exc).__name__}")
            if response.status_code not in _RETRYABLE or attempt == self.retries:
                break
            await asyncio.sleep(self._delay(response, attempt))
        assert response is not None
        if response.status_code not in _CACHEABLE:
            return FetchResult(status=response.status_code, error=f"HTTP {response.status_code}")
        body = response.text
        if self.cache is not None:
            self.cache.set(key, response.status_code, body)
        return FetchResult(status=response.status_code, data=_loads(body))

    def _delay(self, response: httpx.Response, attempt: int) -> float:
        """Honour a short Retry-After, otherwise back off linearly."""
        try:
            retry_after = float(response.headers.get("retry-after", ""))
        except ValueError:
            retry_after = 0.0
        return min(3.0, max(retry_after, self.backoff * (attempt + 1))) if self.backoff else 0.0

    async def head(self, url: str) -> FetchResult:
        """Check that a URL resolves. Falls back to GET for servers that reject HEAD."""
        key = f"HEAD {url}"
        if self.cache is not None and (hit := self.cache.get(key)) is not None:
            return FetchResult(status=hit[0], from_cache=True)
        try:
            response = await self._client.head(url)
            if response.status_code in (403, 405, 501):
                response = await self._client.get(url)
        except httpx.HTTPError as exc:
            return FetchResult(status=0, error=f"network error: {type(exc).__name__}")
        status = 200 if response.status_code < 400 else response.status_code
        if self.cache is not None and status in _CACHEABLE:
            self.cache.set(key, status, "")
        if status in _CACHEABLE:
            return FetchResult(status=status)
        return FetchResult(status=status, error=f"HTTP {status}")

    async def aclose(self) -> None:
        await self._client.aclose()


def _loads(body: str) -> Any:
    if not body:
        return None
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return None


# --------------------------------------------------------------------------- fixtures


class FixtureTransport(httpx.AsyncBaseTransport):
    """Replays recorded responses so the demo works offline and tests never hit the network.

    Unknown URLs return 503, which the pipeline treats as "source unavailable".
    """

    def __init__(self, responses: dict[str, dict[str, Any]]) -> None:
        self.responses = responses
        self.requests: list[str] = []

    @classmethod
    def from_file(cls, path: str | Path) -> FixtureTransport:
        raw = Path(path).read_bytes()
        if str(path).endswith(".gz"):
            raw = gzip.decompress(raw)
        return cls(json.loads(raw))

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        key = f"{request.method} {request.url}"
        self.requests.append(key)
        entry = self.responses.get(key)
        if entry is None and request.method == "HEAD":
            entry = self.responses.get(f"GET {request.url}")
        if entry is None:
            return httpx.Response(503, text="not in fixture", request=request)
        headers = {"location": entry["location"]} if entry.get("location") else None
        return httpx.Response(entry["status"], text=entry.get("body", ""), headers=headers, request=request)


class RecordingTransport(httpx.AsyncBaseTransport):
    """Wraps a real transport and remembers every response (used to build demo fixtures)."""

    def __init__(
        self,
        inner: httpx.AsyncBaseTransport | None = None,
        seed: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.inner = inner or httpx.AsyncHTTPTransport()
        self.seed = seed or {}
        self.recorded: dict[str, dict[str, Any]] = {}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        key = f"{request.method} {request.url}"
        if key in self.seed:  # already recorded: keep it, skip the network
            self.recorded[key] = entry = self.seed[key]
            headers = {"location": entry["location"]} if entry.get("location") else None
            return httpx.Response(entry["status"], text=entry.get("body", ""), headers=headers, request=request)
        response = await self.inner.handle_async_request(request)
        body = await response.aread()
        text = body.decode("utf-8", errors="replace")
        if response.status_code in _CACHEABLE or response.status_code < 400:
            entry: dict[str, Any] = {"status": response.status_code, "body": text}
            if "location" in response.headers:
                entry["location"] = response.headers["location"]
            self.recorded[f"{request.method} {request.url}"] = entry
        headers = [
            (k, v)
            for k, v in response.headers.items()
            if k.lower() not in {"content-encoding", "content-length", "transfer-encoding"}
        ]
        return httpx.Response(response.status_code, content=body, headers=headers, request=request)

    def dump(self, path: str | Path) -> None:
        recorded = {key: {**entry, "body": _compact(entry.get("body", ""))} for key, entry in self.recorded.items()}
        data = json.dumps(recorded, sort_keys=True, ensure_ascii=False).encode()
        Path(path).write_bytes(gzip.compress(data, mtime=0) if str(path).endswith(".gz") else data)


# Fields the verifier never reads; dropping them keeps recorded fixtures small and reviewable.
_UNUSED_FIELDS = frozenset({"reference", "abstract", "abstract_inverted_index", "referenced_works", "related_works"})


def _compact(body: str) -> str:
    data = _loads(body)
    if data is None:
        return body

    def strip(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: strip(v) for k, v in node.items() if k not in _UNUSED_FIELDS}
        if isinstance(node, list):
            return [strip(v) for v in node]
        return node

    return json.dumps(strip(data), ensure_ascii=False)
