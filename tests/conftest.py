"""Shared fixtures. No test touches the network: every HTTP call goes through a MockTransport."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from receipts.http import Fetcher

Handler = Callable[[httpx.Request], httpx.Response]


def wiki_payload(*pages: tuple[str, str]) -> dict[str, Any]:
    """A MediaWiki generator=search response with (title, lead extract) pages."""
    return {
        "query": {
            "pages": [
                {
                    "title": title,
                    "index": i + 1,
                    "extract": extract,
                    "fullurl": f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}",
                }
                for i, (title, extract) in enumerate(pages)
            ]
        }
    }


class Router:
    """Minimal request router for httpx.MockTransport."""

    def __init__(self) -> None:
        self.routes: list[tuple[Callable[[httpx.Request], bool], Handler]] = []
        self.calls: list[httpx.Request] = []

    def add(self, match: Callable[[httpx.Request], bool], handler: Handler) -> Router:
        self.routes.append((match, handler))
        return self

    def json(self, match: Callable[[httpx.Request], bool], payload: Any, status: int = 200) -> Router:
        return self.add(match, lambda r: httpx.Response(status, json=payload))

    def wiki(self, query_contains: str, *pages: tuple[str, str]) -> Router:
        def match(r: httpx.Request) -> bool:
            q = parse_qs(urlparse(str(r.url)).query).get("gsrsearch", [""])[0]
            return "wikipedia.org" in r.url.host and query_contains.lower() in q.lower()

        return self.json(match, wiki_payload(*pages))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        for match, handler in self.routes:
            if match(request):
                return handler(request)
        if "wikipedia.org" in request.url.host:
            return httpx.Response(200, json={"batchcomplete": True})  # no results
        return httpx.Response(404, json={"status": "not found"})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


@pytest.fixture
def router() -> Router:
    return Router()


@pytest.fixture
def make_fetcher() -> Callable[..., Fetcher]:
    def make(handler: Handler, **kwargs: Any) -> Fetcher:
        kwargs.setdefault("backoff", 0)
        return Fetcher(transport=httpx.MockTransport(handler), **kwargs)

    return make


def crossref_work(title: str, year: int, families: list[str], doi: str) -> dict[str, Any]:
    return {
        "title": [title],
        "issued": {"date-parts": [[year]]},
        "author": [{"family": f} for f in families],
        "DOI": doi,
    }


def openalex_work(title: str, year: int, names: list[str], doi: str | None) -> dict[str, Any]:
    return {
        "id": "https://openalex.org/W1",
        "display_name": title,
        "publication_year": year,
        "authorships": [{"author": {"display_name": n}} for n in names],
        "doi": f"https://doi.org/{doi}" if doi else None,
    }


def dumps(obj: Any) -> str:
    return json.dumps(obj)
