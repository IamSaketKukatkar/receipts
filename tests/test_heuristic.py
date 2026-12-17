import pytest

from receipts.judges.heuristic import judge_claim
from receipts.models import Claim, Passage, Span, Verdict


def claim(text: str, subject: str | None = None) -> Claim:
    return Claim(id="c1", text=text, span=Span(start=0, end=len(text)), sentence_index=0, subject=subject)


def passage(text: str, title: str = "Apollo 11") -> Passage:
    return Passage(text=text, source_title=title, source_url=f"https://en.wikipedia.org/wiki/{title}")


APOLLO = passage("Apollo 11 (July 16-24, 1969) was the American spaceflight that first landed humans on the Moon.")


def test_matching_year_is_supported():
    j = judge_claim(claim("Apollo 11 landed humans on the Moon in 1969."), [APOLLO])
    assert j.verdict is Verdict.SUPPORTED
    assert j.evidence == APOLLO


def test_conflicting_year_is_contradicted():
    j = judge_claim(claim("Apollo 11 landed humans on the Moon in 1968."), [APOLLO])
    assert j.verdict is Verdict.CONTRADICTED
    assert "1969" in j.reason and "1968" in j.reason


def test_conflicting_quantity_in_same_unit_is_contradicted():
    everest = passage("Its height was most recently measured in 2020 as 8,848.86 m (29,031 ft).", title="Mount Everest")
    j = judge_claim(claim("Its height is 7,849 metres.", subject="Mount Everest"), [everest])
    assert j.verdict is Verdict.CONTRADICTED
    assert "8,848.86" in j.reason


def test_rounded_quantity_is_supported():
    everest = passage("Its height was measured as 8,848.86 m (29,031 ft).", title="Mount Everest")
    j = judge_claim(claim("Its height is 8,849 metres.", subject="Mount Everest"), [everest])
    assert j.verdict is Verdict.SUPPORTED


def test_nearby_but_different_figure_is_not_support():
    everest = passage("Climbers first went above 8,000 m (26,247 ft) in 1922.", title="Mount Everest")
    j = judge_claim(claim("Mount Everest is 7,849 metres tall."), [everest])
    assert j.verdict is not Verdict.SUPPORTED


def test_off_topic_passage_is_unverifiable_not_contradicted():
    other = passage("The Beatles released Abbey Road in 1969.", title="Abbey Road")
    j = judge_claim(claim("The Eiffel Tower was completed in 1887."), [other])
    assert j.verdict is Verdict.UNVERIFIABLE


def test_no_passages_is_unverifiable():
    assert judge_claim(claim("Apollo 11 landed in 1969."), []).verdict is Verdict.UNVERIFIABLE


def test_statement_without_numbers_needs_entities_and_overlap():
    nile = passage(
        "The Nile is a major north-flowing river in northeastern Africa. It flows into the Mediterranean Sea.",
        title="Nile",
    )
    ok = judge_claim(claim("The Nile is a river in northeastern Africa that flows into the Mediterranean Sea."), [nile])
    assert ok.verdict is Verdict.SUPPORTED
    missing = judge_claim(claim("The Nile is a river in northeastern Africa that flows into the Red Sea."), [nile])
    assert missing.verdict is Verdict.UNVERIFIABLE


@pytest.mark.parametrize("negated", ["The Nile does not flow into the Mediterranean Sea in northeastern Africa."])
def test_negation_mismatch_is_not_supported(negated):
    nile = passage("The Nile in northeastern Africa flows into the Mediterranean Sea.", title="Nile")
    assert judge_claim(claim(negated), [nile]).verdict is Verdict.UNVERIFIABLE
