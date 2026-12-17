"""Offline verifier: entity, number and date matching against retrieved passages.

It is intentionally conservative. It only says *Contradicted* when a passage
that is clearly about the same thing states a different year or a different
quantity in the same unit; anything it cannot pin down stays *Unverifiable*.
"""

from __future__ import annotations

import re

from ..models import Claim, Judgment, Passage, Verdict
from ..text import Quantity, content_terms, entities, figures_close, measures, normalize, years

RELEVANT = 0.5  # share of claim terms a passage must cover to count as "about" the claim
STRONG = 0.6  # needed before we are willing to call a contradiction
SUPPORT_NO_NUMBERS = 0.75

_UNIT_ALIASES = {
    "metres": "m", "meters": "m", "metre": "m", "meter": "m", "m": "m",
    "kilometres": "km", "kilometers": "km", "km": "km",
    "feet": "ft", "foot": "ft", "ft": "ft", "miles": "mi", "mi": "mi",
    "percent": "%", "%": "%", "million": "million", "billion": "billion",
}  # fmt: skip
_NEGATION = re.compile(r"\b(not|never|no longer|none|neither)\b", re.IGNORECASE)


def _unit(q: Quantity) -> str | None:
    return _UNIT_ALIASES.get(q.unit or "", q.unit)


_close = figures_close


def _topical(claim: Claim, passage: Passage) -> float:
    terms = content_terms(claim.text)
    if claim.subject:
        terms |= content_terms(claim.subject)
    if not terms:
        return 0.0
    passage_terms = content_terms(passage.text) | content_terms(passage.source_title)
    return len(terms & passage_terms) / len(terms)


def _fmt_years(values: set[int]) -> str:
    return ", ".join(str(v) for v in sorted(values))


class HeuristicJudge:
    name = "heuristic"

    async def judge(self, claim: Claim, passages: list[Passage]) -> Judgment:
        return judge_claim(claim, passages)


def judge_claim(claim: Claim, passages: list[Passage]) -> Judgment:
    if not passages:
        return Judgment(verdict=Verdict.UNVERIFIABLE, reason="No relevant source was found.", confidence=0.3)

    ranked = sorted(((p, _topical(claim, p)) for p in passages), key=lambda x: x[1], reverse=True)
    relevant = [(p, t) for p, t in ranked if t >= RELEVANT]
    if not relevant:
        return Judgment(
            verdict=Verdict.UNVERIFIABLE,
            reason="Sources were found, but none discuss this claim directly.",
            evidence=ranked[0][0],
            confidence=0.3,
        )

    claim_years = years(claim.text)
    claim_measures = measures(claim.text)

    if claim_years or claim_measures:
        # 1) Support: one passage carries every year and quantity in the claim.
        for passage, topical in relevant:
            p_years = years(passage.text)
            p_measures = measures(passage.text)
            years_ok = claim_years <= p_years
            measures_ok = all(any(_close(c.value, p.value) for p in p_measures) for c in claim_measures)
            if years_ok and measures_ok:
                figures = [c.raw for c in claim_measures] + [str(y) for y in sorted(claim_years)]
                return Judgment(
                    verdict=Verdict.SUPPORTED,
                    reason=f"The source states {', '.join(figures)}, matching the claim.",
                    evidence=passage,
                    confidence=min(0.95, 0.6 + topical * 0.35),
                )

        # 2) Contradiction: a strongly on-topic passage gives a different figure.
        for passage, topical in relevant:
            if topical < STRONG:
                continue
            p_years = years(passage.text)
            if claim_years and p_years and not (claim_years & p_years) and not claim_measures:
                return Judgment(
                    verdict=Verdict.CONTRADICTED,
                    reason=f"The source gives {_fmt_years(p_years)}, not {_fmt_years(claim_years)}.",
                    evidence=passage,
                    confidence=min(0.9, 0.5 + topical * 0.4),
                )
            for c in claim_measures:
                same_unit = [p for p in measures(passage.text) if _unit(p) and _unit(p) == _unit(c)]
                if same_unit and not any(_close(c.value, p.value) for p in same_unit):
                    stated = same_unit[0]
                    return Judgment(
                        verdict=Verdict.CONTRADICTED,
                        reason=f"The source gives {stated.raw} {stated.unit}, not {c.raw} {c.unit}.",
                        evidence=passage,
                        confidence=min(0.9, 0.5 + topical * 0.4),
                    )

        return Judgment(
            verdict=Verdict.UNVERIFIABLE,
            reason="Sources cover the topic but do not state this figure.",
            evidence=relevant[0][0],
            confidence=0.35,
        )

    # No numbers: require near-complete term overlap and every named entity present.
    passage, topical = relevant[0]
    haystack = normalize(f"{passage.source_title} {passage.text}").lower()
    ents = [e for e in entities(claim.text) if e.lower() not in {"it", "he", "she", "they"}]
    missing = [e for e in ents if e.lower() not in haystack]
    negation_flip = bool(_NEGATION.search(claim.text)) != bool(_NEGATION.search(passage.text))
    if topical >= SUPPORT_NO_NUMBERS and not missing and not negation_flip:
        return Judgment(
            verdict=Verdict.SUPPORTED,
            reason="The source makes the same statement about the same entities.",
            evidence=passage,
            confidence=min(0.85, 0.4 + topical * 0.45),
        )
    reason = "The source is related but does not clearly state this."
    if missing:
        reason = f"The source does not mention {', '.join(missing[:2])}."
    return Judgment(verdict=Verdict.UNVERIFIABLE, reason=reason, evidence=passage, confidence=0.35)
