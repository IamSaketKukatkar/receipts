"""The audit pipeline: extract, retrieve, judge, score.

``Auditor.stream`` yields events as results arrive so the UI can mark up the
document claim by claim; ``Auditor.run`` collects them into a ``Report``.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from .citations import find_citations
from .claims import extract_claims
from .http import Fetcher
from .judges import HeuristicJudge, Judge
from .models import (
    Citation,
    CitationResult,
    CitationStatus,
    Claim,
    ClaimResult,
    Report,
    SkippedSentence,
    Verdict,
)
from .scoring import count, grade, summarize, trust_score
from .sources import scholarly, wikipedia

Event = dict[str, Any]


class Auditor:
    def __init__(
        self, fetcher: Fetcher, judge: Judge | None = None, concurrency: int = 4, sources: str = "live"
    ) -> None:
        self.fetcher = fetcher
        self.judge = judge or HeuristicJudge()
        self.sources = sources
        self._sem = asyncio.Semaphore(concurrency)

    async def check_claim(self, claim: Claim) -> ClaimResult:
        async with self._sem:
            retrieval = await wikipedia.retrieve(self.fetcher, claim)
            if retrieval.unavailable:
                return ClaimResult(
                    claim=claim,
                    verdict=Verdict.UNVERIFIABLE,
                    reason="Source unavailable: Wikipedia could not be reached, so this claim was not checked.",
                    judge=self.judge.name,
                    source_unavailable=True,
                    confidence=0.0,
                )
            judgment = await self.judge.judge(claim, retrieval.passages)
            return ClaimResult(
                claim=claim,
                verdict=judgment.verdict,
                reason=judgment.reason,
                evidence=judgment.evidence,
                confidence=round(judgment.confidence, 2),
                judge=self.judge.name,
            )

    async def check_citation(self, citation: Citation) -> CitationResult:
        async with self._sem:
            try:
                return await scholarly.verify_citation(self.fetcher, citation)
            except Exception:  # malformed index payloads must not sink the audit
                return CitationResult(
                    citation=citation,
                    status=CitationStatus.UNVERIFIABLE,
                    reason="Source unavailable: the index returned an unexpected response.",
                )

    async def stream(self, text: str) -> AsyncIterator[Event]:
        claims, skipped = extract_claims(text)
        citations = find_citations(text)
        # Sentences that carry a reference are checked as references, not as claims.
        cited = [(c.span.start, c.span.end) for c in citations]
        kept: list[Claim] = []
        for c in claims:
            if any(c.span.start < e and s < c.span.end for s, e in cited):
                skipped.append(
                    SkippedSentence(text=c.text, span=c.span, reason="Cites a reference, checked under References")
                )
            else:
                kept.append(c)
        claims = kept
        skipped.sort(key=lambda s: s.span.start)

        yield {
            "type": "start",
            "claims": [c.model_dump() for c in claims],
            "skipped": [s.model_dump() for s in skipped],
            "citations": [c.model_dump() for c in citations],
            "judge": self.judge.name,
            "sources": self.sources,
        }

        claim_results: dict[str, ClaimResult] = {}
        citation_results: dict[str, CitationResult] = {}
        tasks: list[asyncio.Task[Any]] = [asyncio.create_task(self.check_claim(c)) for c in claims]
        tasks += [asyncio.create_task(self.check_citation(c)) for c in citations]
        try:
            for finished in asyncio.as_completed(tasks):
                result = await finished
                if isinstance(result, ClaimResult):
                    claim_results[result.claim.id] = result
                    yield {"type": "claim", "result": result.model_dump()}
                else:
                    citation_results[result.citation.id] = result
                    yield {"type": "citation", "result": result.model_dump()}
        finally:
            for t in tasks:
                t.cancel()

        ordered_claims = [claim_results[c.id] for c in claims]
        ordered_citations = [citation_results[c.id] for c in citations]
        score = trust_score(ordered_claims, ordered_citations)
        report = Report(
            text=text,
            claims=ordered_claims,
            skipped=skipped,
            citations=ordered_citations,
            trust_score=score,
            grade=grade(score),
            summary=summarize(ordered_claims, ordered_citations),
            counts=count(ordered_claims, ordered_citations),
            judge=self.judge.name,
            sources=self.sources,
        )
        yield {"type": "done", "report": report.model_dump()}

    async def run(self, text: str) -> Report:
        report: Report | None = None
        async for event in self.stream(text):
            if event["type"] == "done":
                report = Report.model_validate(event["report"])
        assert report is not None
        return report
