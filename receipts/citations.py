"""Find references in AI-written text: DOIs, URLs and author-year citations."""

from __future__ import annotations

import re

from .models import Citation, CitationKind, Span

_DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>,;]+)", re.IGNORECASE)
_URL = re.compile(r"https?://[^\s<>\"')\]]+", re.IGNORECASE)
_SURNAME = r"[A-Z][A-Za-z'\-]+(?:\s(?:van|von|de|der)\s[A-Z][A-Za-z'\-]+)?"
_AUTHORS = (
    rf"(?P<authors>{_SURNAME}(?:,\s*(?:[A-Z]\.\s*)+)?"
    rf"(?:\s*(?:,|&|and)\s*{_SURNAME}(?:,\s*(?:[A-Z]\.\s*)+)?)*"
    r"(?:\s+et\s+al\.?)?)"
)
# Smith et al. (2019). Title. / Smith, J. & Patel, R. (2019) "Title"
_NARRATIVE = re.compile(rf"{_AUTHORS}\s*\((?P<year>(?:19|20)\d{{2}})[a-z]?\)", re.UNICODE)
# (Smith et al., 2019)
_PARENTHETICAL = re.compile(rf"\({_AUTHORS},?\s+(?P<year>(?:19|20)\d{{2}})[a-z]?\)")
_TITLE_AFTER = re.compile(
    r"""^\s*[.,:]?\s*(?:,\s*)?(?:["“](?P<quoted>[^"”]{8,300})["”]|"""
    r"""(?P<plain>[A-Z][^.?!\n]{8,300}[.?!]))"""
)
_NOT_AUTHORS = {"In", "The", "According", "See", "As", "Published", "Since", "From", "By", "This", "That"}
_TRAILING = ".,;:)]}'\""


def _clean_doi(doi: str) -> str:
    return doi.rstrip(_TRAILING).lower()


def _split_authors(raw: str) -> list[str]:
    raw = re.sub(r"\bet\s+al\.?", "", raw)
    raw = re.sub(r",\s*(?:[A-Z]\.\s*)+", "", raw)  # drop initials
    names = re.split(r"\s*(?:,|&|\band\b)\s*", raw)
    return [n.strip() for n in names if n.strip() and n.strip() not in _NOT_AUTHORS]


def _title_after(text: str, pos: int) -> str | None:
    m = _TITLE_AFTER.match(text[pos : pos + 320])
    if not m:
        return None
    title = (m.group("quoted") or m.group("plain") or "").strip().rstrip(".")
    # A "title" that reads like a sentence about the work is not a title.
    if re.match(r"(?i)(showed|found|shows|demonstrated|reported|argued|proposed|introduced)\b", title):
        return None
    if re.search(r"(?i)\bdoi\b|https?://|\b10\.\d{4,}", title):
        return None  # "Nature: doi:10.1038/..." is a venue and an identifier, not a title
    min_words = 2 if m.group("quoted") else 3
    return title if len(title.split()) >= min_words else None


def find_citations(text: str) -> list[Citation]:
    found: list[Citation] = []
    taken: list[tuple[int, int]] = []

    def overlaps(start: int, end: int) -> bool:
        return any(start < e and end > s for s, e in taken)

    # Author-year first, so a DOI that belongs to a reference line is merged into it.
    for pattern in (_NARRATIVE, _PARENTHETICAL):
        for m in pattern.finditer(text):
            authors = _split_authors(m.group("authors"))
            if not authors:
                continue
            start, end = m.start(), m.end()
            if overlaps(start, end):
                continue
            title = _title_after(text, end) if pattern is _NARRATIVE else None
            strong = (
                pattern is _PARENTHETICAL
                or title is not None
                or len(authors) > 1
                or re.search(r"et\s+al|[A-Z]\.", m.group("authors")) is not None
            )
            if not strong:  # "Paris (2024)" is a place and a year, not a reference
                continue
            raw_end = end
            if title:
                raw_end = text.find(title, end) + len(title) + 1
            # A DOI belongs to this reference only if it follows closely on the same line.
            line_end = text.find("\n", raw_end)
            window_end = min(len(text) if line_end == -1 else line_end, raw_end + 80)
            doi_match = _DOI.search(text, raw_end, window_end)
            if doi_match:
                raw_end = max(raw_end, doi_match.end())
            raw_end = min(raw_end, len(text))
            taken.append((start, raw_end))
            found.append(
                Citation(
                    id="",
                    kind=CitationKind.AUTHOR_YEAR,
                    raw=text[start:raw_end].strip(),
                    span=Span(start=start, end=raw_end),
                    authors=authors,
                    year=int(m.group("year")),
                    title=title,
                    doi=_clean_doi(doi_match.group(1)) if doi_match else None,
                )
            )

    for m in _DOI.finditer(text):
        if overlaps(m.start(), m.end()):
            continue
        doi = _clean_doi(m.group(1))
        start = m.start()
        prefix = text[max(0, start - 16) : start].lower()
        for p in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "doi.org/", "doi: ", "doi:"):
            if prefix.endswith(p):
                start -= len(p)
                break
        end = m.start() + len(m.group(1).rstrip(_TRAILING))
        taken.append((start, end))
        found.append(
            Citation(id="", kind=CitationKind.DOI, raw=text[start:end], span=Span(start=start, end=end), doi=doi)
        )

    for m in _URL.finditer(text):
        url = m.group(0).rstrip(_TRAILING)
        if overlaps(m.start(), m.start() + len(url)):
            continue
        taken.append((m.start(), m.start() + len(url)))
        found.append(
            Citation(
                id="", kind=CitationKind.URL, raw=url, span=Span(start=m.start(), end=m.start() + len(url)), url=url
            )
        )

    found.sort(key=lambda c: c.span.start)
    for i, c in enumerate(found, start=1):
        c.id = f"r{i}"
    return found
