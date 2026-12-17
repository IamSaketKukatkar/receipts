from receipts.models import (
    Citation,
    CitationKind,
    CitationResult,
    CitationStatus,
    Claim,
    ClaimResult,
    Span,
    Verdict,
)
from receipts.scoring import grade, summarize, trust_score


def result(verdict: Verdict) -> ClaimResult:
    c = Claim(id="c", text="x", span=Span(start=0, end=1), sentence_index=0)
    return ClaimResult(claim=c, verdict=verdict, reason="", judge="test")


def ref(status: CitationStatus) -> CitationResult:
    c = Citation(id="r", kind=CitationKind.DOI, raw="doi", span=Span(start=0, end=1))
    return CitationResult(citation=c, status=status, reason="")


def test_all_supported_scores_100():
    assert trust_score([result(Verdict.SUPPORTED)] * 3, []) == 100


def test_unverifiable_gets_partial_credit_and_fabrication_is_penalised():
    claims = [result(Verdict.SUPPORTED), result(Verdict.UNVERIFIABLE)]
    assert trust_score(claims, []) == 70
    assert trust_score(claims, [ref(CitationStatus.FABRICATED)]) == 55


def test_score_is_clamped_and_none_when_empty():
    assert trust_score([result(Verdict.CONTRADICTED)], [ref(CitationStatus.FABRICATED)]) == 0
    assert trust_score([], []) is None
    assert grade(None) == "Nothing to check"


def test_summary_reads_naturally():
    text = summarize(
        [result(Verdict.SUPPORTED), result(Verdict.CONTRADICTED)],
        [ref(CitationStatus.FABRICATED), ref(CitationStatus.REAL)],
    )
    assert text == "1 of 2 claims supported by sources, 1 contradicted. 1 reference appears to be fabricated."
