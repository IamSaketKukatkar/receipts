"""Turn free text into atomic, checkable factual claims.

The extractor is rule-based on purpose: it is deterministic, fast, keeps exact
character offsets (so the UI can highlight the original text), and its
decisions are explainable ("skipped: hedged").
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Claim, SkippedSentence, Span
from .text import entities, normalize, quantities

_ABBREVIATIONS = {
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "e.g", "i.e", "al", "inc",
    "ltd", "co", "corp", "fig", "no", "vol", "approx", "ca", "u.s", "u.k", "jan", "feb", "mar",
    "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec", "mt",
}  # fmt: skip

_HEDGES = re.compile(
    r"\b(may|might|could|possibly|perhaps|probably|likely|unlikely|arguably|seems?|appears? to|"
    r"suggests?|reportedly|allegedly|rumou?red|i think|i believe|i feel|in my opinion|"
    r"it is (?:often )?said|some (?:people|say|argue|believe)|many (?:people )?believe)\b",
    re.IGNORECASE,
)
_OPINION = re.compile(
    r"\b(best|worst|greatest|most beautiful|beautiful|amazing|incredible|wonderful|terrible|"
    r"awesome|fascinating|interesting|impressive|remarkable|should|must|need to|you can|"
    r"i recommend|highly recommend|worth (?:a )?visit(?:ing)?|favou?rite)\b",
    re.IGNORECASE,
)
_META = re.compile(
    r"^(sure|certainly|of course|great question|here(?:'s| is| are)|let me|i hope|hope this|"
    r"in summary|in conclusion|overall|to summari[sz]e|feel free|let me know|note that|"
    r"references?:?$|sources?:?$|bibliography)",
    re.IGNORECASE,
)
_PRONOUN_START = re.compile(r"^(it|he|she|they|this|these|its|his|her|their)\b", re.IGNORECASE)
_FACT_VERB = re.compile(
    r"\b(is|are|was|were|has|had|have|became|won|wrote|founded|invented|discovered|built|"
    r"completed|opened|designed|located|born|died|released|published|launched|landed|"
    r"stands|measures|contains|consists|covers|holds|reached|began|ended|signed|elected|"
    r"named|called|developed|created|formed|introduced|established|killed|served|"
    r"flows|lies|runs|borders|orbits|produces|includes|remains|occurs|spans|hosts|leads|"
    r"[a-z]{3,}ed)\b",
    re.IGNORECASE,
)
_CLAUSE_SPLIT = re.compile(r";\s+|,\s+(?:and|while|but|whereas)\s+(?=\S)")
_CITATION_ONLY = re.compile(r"^\s*(\[\d+\]|\(\w+.*\d{4}\)|doi:|https?://)", re.IGNORECASE)


@dataclass(frozen=True)
class _Sentence:
    text: str
    start: int
    end: int


def split_sentences(text: str) -> list[_Sentence]:
    """Split text into sentences, keeping exact offsets into ``text``."""
    sentences: list[_Sentence] = []
    start = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        boundary = False
        if ch == "\n" and ((i + 1 < n and text[i + 1] == "\n") or _line_is_item(text, i)):
            boundary = True
        elif ch in ".!?":
            j = i + 1
            while j < n and text[j] in "\"')]”’":
                j += 1
            if j >= n or text[j].isspace():
                k = j
                while k < n and text[k] in " \t":
                    k += 1
                next_char = text[k] if k < n else ""
                if (ch == "." and _is_abbreviation(text, i)) or (ch == "." and next_char and next_char.islower()):
                    boundary = False
                else:
                    boundary = True
                    i = j - 1
        if boundary:
            _push(sentences, text, start, i + 1)
            start = i + 1
        i += 1
    _push(sentences, text, start, n)
    return sentences


def _line_is_item(text: str, i: int) -> bool:
    """A single newline is a boundary when the next line looks like a list item or heading."""
    rest = text[i + 1 : i + 6]
    return bool(re.match(r"\s*([-*•]|\d+[.)]|#)", rest))


def _is_abbreviation(text: str, dot: int) -> bool:
    m = re.search(r"([A-Za-z][A-Za-z.]*)$", text[max(0, dot - 12) : dot])
    if not m:
        # decimal number such as 3.5 is handled by the "next char" rule
        return False
    word = m.group(1).lower()
    if word in _ABBREVIATIONS:
        return True
    # single initials: "J. R. R. Tolkien", "Smith, J."
    return len(word) == 1 and text[dot - 1].isupper()


def _push(out: list[_Sentence], text: str, start: int, end: int) -> None:
    chunk = text[start:end]
    stripped = chunk.strip()
    if not stripped:
        return
    lead = len(chunk) - len(chunk.lstrip())
    # strip list markers but keep offsets correct
    marker = re.match(r"([-*•]|\d+[.)]|#+)\s+", stripped)
    if marker:
        lead += marker.end()
        stripped = stripped[marker.end() :]
    s = start + lead
    out.append(_Sentence(stripped, s, s + len(stripped)))


def classify(sentence: str) -> str | None:
    """Return a skip reason, or ``None`` if the sentence is a factual claim."""
    s = normalize(sentence).strip()
    words = s.split()
    if len(words) < 4:
        return "Too short to check"
    if s.endswith("?"):
        return "Question"
    if _META.match(s):
        return "Framing, not a claim"
    if _CITATION_ONLY.match(s):
        return "Reference entry"
    if _HEDGES.search(s):
        return "Hedged statement"
    if _OPINION.search(s):
        return "Opinion or advice"
    has_signal = bool(quantities(s)) or len(entities(s)) >= 1 or bool(_PRONOUN_START.match(s))
    if not has_signal:
        return "No checkable specifics"
    if not _FACT_VERB.search(s):
        return "No factual assertion"
    return None


def _clauses(sentence: _Sentence) -> list[_Sentence]:
    """Split compound sentences into atomic clauses when both halves stand alone."""
    parts: list[_Sentence] = []
    cursor = 0
    text = sentence.text
    for m in _CLAUSE_SPLIT.finditer(text):
        left = text[cursor : m.start()]
        right = text[m.end() :]
        if len(left.split()) >= 4 and len(right.split()) >= 4 and _FACT_VERB.search(right):
            parts.append(_Sentence(left, sentence.start + cursor, sentence.start + m.start()))
            cursor = m.end()
    parts.append(_Sentence(text[cursor:], sentence.start + cursor, sentence.end))
    return parts


def _subject_of(text: str) -> str | None:
    ents = entities(text)
    return ents[0] if ents else None


def extract_claims(text: str) -> tuple[list[Claim], list[SkippedSentence]]:
    claims: list[Claim] = []
    skipped: list[SkippedSentence] = []
    subject: str | None = None
    for index, sentence in enumerate(split_sentences(text)):
        reason = classify(sentence.text)
        own_subject = _subject_of(sentence.text)
        if reason is not None:
            skipped.append(
                SkippedSentence(text=sentence.text, span=Span(start=sentence.start, end=sentence.end), reason=reason)
            )
            continue
        previous_clause: str | None = None
        for clause in _clauses(sentence):
            clause_text = clause.text.strip().rstrip(",;")
            if not clause_text:
                continue
            pronoun = bool(_PRONOUN_START.match(clause_text))
            if pronoun and previous_clause and entities(previous_clause):
                # "Google released BERT in 2018, and it ..." - the nearest antecedent wins.
                clause_subject = entities(previous_clause)[-1]
            elif pronoun:
                clause_subject = subject
            else:
                clause_subject = _subject_of(clause_text) or subject
            previous_clause = clause_text
            claims.append(
                Claim(
                    id=f"c{len(claims) + 1}",
                    text=clause_text,
                    span=Span(start=clause.start, end=clause.start + len(clause_text)),
                    sentence_index=index,
                    subject=clause_subject,
                )
            )
        if own_subject and not _PRONOUN_START.match(sentence.text):
            subject = own_subject
    return claims, skipped
