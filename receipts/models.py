"""Data model shared by the pipeline, the judges and the HTTP API."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class Verdict(StrEnum):
    SUPPORTED = "supported"
    CONTRADICTED = "contradicted"
    UNVERIFIABLE = "unverifiable"


class CitationStatus(StrEnum):
    REAL = "real"
    FABRICATED = "fabricated"
    MISMATCHED = "mismatched"
    UNVERIFIABLE = "unverifiable"


class CitationKind(StrEnum):
    DOI = "doi"
    URL = "url"
    AUTHOR_YEAR = "author_year"


class Span(BaseModel):
    """Character offsets into the original text (end is exclusive)."""

    start: int
    end: int


class Claim(BaseModel):
    id: str
    text: str
    span: Span
    sentence_index: int
    subject: str | None = Field(
        default=None, description="Topic carried over from earlier sentences for pronoun claims."
    )


class SkippedSentence(BaseModel):
    text: str
    span: Span
    reason: str


class Passage(BaseModel):
    """A retrieved evidence snippet."""

    text: str
    source_title: str
    source_url: str
    score: float = 0.0


class Judgment(BaseModel):
    verdict: Verdict
    reason: str
    evidence: Passage | None = None
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class ClaimResult(BaseModel):
    claim: Claim
    verdict: Verdict
    reason: str
    evidence: Passage | None = None
    confidence: float = 0.5
    judge: str
    source_unavailable: bool = False


class Citation(BaseModel):
    id: str
    kind: CitationKind
    raw: str
    span: Span
    doi: str | None = None
    url: str | None = None
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    title: str | None = None


class CitationRecord(BaseModel):
    """What a scholarly index says about a work."""

    title: str
    year: int | None = None
    authors: list[str] = Field(default_factory=list)
    doi: str | None = None
    url: str | None = None
    source: str


class CitationResult(BaseModel):
    citation: Citation
    status: CitationStatus
    reason: str
    match: CitationRecord | None = None
    mismatches: list[str] = Field(default_factory=list)


class Counts(BaseModel):
    supported: int = 0
    contradicted: int = 0
    unverifiable: int = 0
    citations_real: int = 0
    citations_fabricated: int = 0
    citations_mismatched: int = 0
    citations_unverifiable: int = 0


class Report(BaseModel):
    text: str
    claims: list[ClaimResult]
    skipped: list[SkippedSentence]
    citations: list[CitationResult]
    trust_score: int | None
    grade: str
    summary: str
    counts: Counts
    judge: str
    sources: str


class AuditRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    sources: str = Field(default="live", pattern="^(live|demo)$")
