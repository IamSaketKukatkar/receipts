"""FastAPI app: JSON API, a Server-Sent Events stream, and the static UI."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .cache import HttpCache
from .examples import EXAMPLES
from .http import Fetcher, FixtureTransport
from .judges import Judge, judge_from_env
from .models import AuditRequest, Report
from .pipeline import Auditor

PACKAGE_DIR = Path(__file__).parent
STATIC_DIR = PACKAGE_DIR / "static"
DEMO_FIXTURE = PACKAGE_DIR / "fixtures" / "demo_http.json.gz"


def default_cache_path() -> Path:
    return Path(os.environ.get("RECEIPTS_CACHE", Path.home() / ".cache" / "receipts" / "http.sqlite"))


@dataclass
class Settings:
    offline: bool = False
    cache_path: Path | str | None = None
    judge: Judge | None = None
    live_transport: httpx.AsyncBaseTransport | None = None
    demo_fixture: Path = DEMO_FIXTURE
    live_retries: int = 2


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        cache = HttpCache(settings.cache_path or default_cache_path())
        app.state.judge = settings.judge or judge_from_env()
        app.state.live = Fetcher(cache=cache, transport=settings.live_transport, retries=settings.live_retries)
        app.state.demo = Fetcher(transport=FixtureTransport.from_file(settings.demo_fixture), retries=0)
        yield
        await app.state.live.aclose()
        await app.state.demo.aclose()
        cache.close()

    app = FastAPI(title="Receipts", version=__version__, lifespan=lifespan, docs_url="/api/docs", redoc_url=None)

    def auditor_for(request: AuditRequest) -> Auditor:
        sources = "demo" if settings.offline else request.sources
        fetcher = app.state.demo if sources == "demo" else app.state.live
        return Auditor(fetcher, judge=app.state.judge, sources=sources)

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "judge": app.state.judge.name,
            "offline": settings.offline,
        }

    @app.get("/api/examples")
    async def examples() -> list[dict[str, str]]:
        return EXAMPLES

    @app.post("/api/audit", response_model=Report)
    async def audit(request: AuditRequest) -> Report:
        return await auditor_for(request).run(request.text)

    @app.post("/api/audit/stream")
    async def audit_stream(request: AuditRequest) -> StreamingResponse:
        auditor = auditor_for(request)

        async def events() -> AsyncIterator[str]:
            async for event in auditor.stream(request.text):
                yield f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
