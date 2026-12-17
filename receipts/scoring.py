"""Turn individual verdicts into one trust score and a plain-language summary.

Score = share of claims that hold up, where an unverifiable claim counts as
partial credit (absence of evidence is not evidence of error), minus a fixed
penalty for every fabricated or mismatched reference, since invented sources
are the clearest sign an answer cannot be taken on trust.
"""

from __future__ import annotations

from .models import CitationResult, ClaimResult, Counts

UNVERIFIABLE_CREDIT = 0.4
FABRICATED_PENALTY = 15
MISMATCHED_PENALTY = 6


def count(claims: list[ClaimResult], citations: list[CitationResult]) -> Counts:
    c = Counts()
    for r in claims:
        setattr(c, r.verdict.value, getattr(c, r.verdict.value) + 1)
    for r in citations:
        field = f"citations_{r.status.value}"
        setattr(c, field, getattr(c, field) + 1)
    return c


def trust_score(claims: list[ClaimResult], citations: list[CitationResult]) -> int | None:
    if not claims and not citations:
        return None
    counts = count(claims, citations)
    base = 100.0
    if claims:
        base = 100 * (counts.supported + UNVERIFIABLE_CREDIT * counts.unverifiable) / len(claims)
    penalty = FABRICATED_PENALTY * counts.citations_fabricated + MISMATCHED_PENALTY * counts.citations_mismatched
    return max(0, min(100, round(base - penalty)))


def grade(score: int | None) -> str:
    if score is None:
        return "Nothing to check"
    if score >= 85:
        return "Holds up"
    if score >= 65:
        return "Mostly holds up"
    if score >= 40:
        return "Use with caution"
    return "Do not trust"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def summarize(claims: list[ClaimResult], citations: list[CitationResult]) -> str:
    if not claims and not citations:
        return "No checkable factual claims or references were found."
    c = count(claims, citations)
    parts: list[str] = []
    if claims:
        parts.append(f"{c.supported} of {_plural(len(claims), 'claim')} supported by sources")
        if c.contradicted:
            parts.append(f"{c.contradicted} contradicted")
        if c.unverifiable:
            parts.append(f"{c.unverifiable} could not be verified")
    sentence = ", ".join(parts) + "." if parts else ""
    ref_bits: list[str] = []
    if n := c.citations_fabricated:
        ref_bits.append(f"{_plural(n, 'reference')} {'appears' if n == 1 else 'appear'} to be fabricated")
    if n := c.citations_mismatched:
        ref_bits.append(f"{n} {'misstates' if n == 1 else 'misstate'} the real source")
    if ref_bits:
        sentence += " " + "; ".join(ref_bits).capitalize() + "."
    elif citations and c.citations_real == len(citations):
        n = len(citations)
        sentence += " The reference checks out." if n == 1 else f" All {n} references check out."
    return sentence.strip()
