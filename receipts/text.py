"""Small, dependency-free text utilities: tokens, numbers, years, entities."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

STOPWORDS = frozenset(
    """
    a about above after again against all also am an and any are as at be because been before
    being below between both but by can could did do does doing down during each few for from
    further had has have having he her here hers herself him himself his how i if in into is it
    its itself just me more most my myself no nor not now of off on once only or other our ours
    ourselves out over own same she should so some such than that the their theirs them
    themselves then there these they this those through to too under until up very was we were
    what when where which while who whom why will with would you your yours yourself
    yourselves approximately about around roughly nearly almost first known called named
    one became made since later still well many much often new used use
    """.split()
)

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}  # fmt: skip

_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")
# 8,849 / 8849 / 3.14 / 1,000,000 ; percentages handled by caller
_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\w])")
_ENTITY = re.compile(
    r"\b(?:[A-Z][a-zA-Z'\-]+|[A-Z]{2,})"
    r"(?:\s+(?:of|the|de|von|van)?\s*(?:[A-Z][a-zA-Z'\-]+|[A-Z]{2,}))*"
    r"(?:\s+\d{1,3}\b(?![,.]\d))?"  # Apollo 11, Sputnik 1
)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("’", "'").replace("‘", "'")
    text = text.replace("“", '"').replace("”", '"')
    return text.replace("–", "-").replace("—", "-").replace(" ", " ")


def stem(word: str) -> str:
    """A deliberately tiny stemmer: good enough for overlap scoring, never for display."""
    w = word.lower().strip("'-")
    for suffix in ("'s", "ing", "edly", "ed", "es", "s", "ly"):
        if len(w) > len(suffix) + 3 and w.endswith(suffix):
            return w[: -len(suffix)]
    return w


def content_terms(text: str) -> set[str]:
    """Stemmed, stopword-free terms (numbers excluded)."""
    return {stem(w) for w in _WORD.findall(normalize(text)) if w.lower() not in STOPWORDS and len(w) > 1}


@dataclass(frozen=True)
class Quantity:
    value: float
    raw: str
    is_year: bool
    unit: str | None


def _parse_number(raw: str) -> float:
    return float(raw.replace(",", ""))


def quantities(text: str) -> list[Quantity]:
    """Numbers in text, flagged as years where they look like years."""
    text = normalize(text)
    out: list[Quantity] = []
    for m in _NUMBER.finditer(text):
        raw = m.group(1)
        value = _parse_number(raw)
        if _NAME_NUMBER.search(text[: m.start()]) and not ("," in raw or "." in raw or 1000 <= value <= 2100):
            continue  # part of a name or a date: "Apollo 11", "Sputnik 1", "July 20"
        after = text[m.end() : m.end() + 24].lower()
        unit_match = re.match(r"\s*(%|[a-z]+)", after)
        unit = unit_match.group(1) if unit_match else None
        if unit == "percent":
            unit = "%"
        if unit not in _MEASURE_UNITS and unit not in _SCALE_WORDS:
            unit = None
        is_year = "," not in raw and "." not in raw and 1000 <= value <= 2100 and unit not in _MEASURE_UNITS
        out.append(Quantity(value, raw, is_year, None if is_year else unit))
    return out


_MEASURE_UNITS = frozenset(
    {
        "%", "m", "km", "cm", "mm", "metres", "meters", "metre", "meter", "kilometres", "kilometers",
        "feet", "ft", "foot", "kg", "tonnes", "tons", "people", "mi", "miles", "inhabitants",
        "residents", "species", "years", "days", "hours", "minutes", "seconds", "degrees", "km2",
    }
)  # fmt: skip
_SCALE_WORDS = frozenset({"thousand", "million", "billion", "trillion"})
_NAME_NUMBER = re.compile(r"\b[A-Z][A-Za-z\-]*\s$")


FIGURE_TOLERANCE = 0.005  # 8,849 vs 8,848.86 is rounding; 7,849 vs 8,000 is a different number


def figures_close(a: float, b: float) -> bool:
    return abs(a - b) <= FIGURE_TOLERANCE * max(abs(a), abs(b), 1.0)


def years(text: str) -> set[int]:
    return {int(q.value) for q in quantities(text) if q.is_year}


def measures(text: str) -> list[Quantity]:
    return [q for q in quantities(text) if not q.is_year]


def entities(text: str) -> list[str]:
    """Capitalised spans, minus sentence-initial function words."""
    text = normalize(text)
    found: list[str] = []
    for m in _ENTITY.finditer(text):
        span = m.group(0).strip()
        words = span.split()
        while words and words[0].lower() in STOPWORDS:
            words = words[1:]
        if not words:
            continue
        span = re.sub(r"'s$", "", " ".join(words))
        if span.lower() in STOPWORDS or span.lower() in MONTHS:
            continue
        if span not in found:
            found.append(span)
    return found


def similarity(a: str, b: str) -> float:
    """Order-aware title similarity in [0, 1] (case and punctuation ignored)."""
    ta = " ".join(re.findall(r"[a-z0-9]+", normalize(a).lower()))
    tb = " ".join(re.findall(r"[a-z0-9]+", normalize(b).lower()))
    if not ta or not tb:
        return 0.0
    return SequenceMatcher(None, ta, tb, autojunk=False).ratio()
