"""Verify references against Crossref and OpenAlex (free, no key).

Status rules:

* **Real** - the DOI or title resolves to a work whose year and authors agree.
* **Mismatched** - the work exists, but the text gets its year, authors or title wrong.
* **Fabricated** - neither index knows the DOI, or nothing close to the title exists.
* **Unverifiable** - an index was unreachable, or there is nothing to look up.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from ..http import Fetcher
from ..models import Citation, CitationKind, CitationRecord, CitationResult, CitationStatus
from ..text import normalize, similarity

CROSSREF = "https://api.crossref.org/works"
OPENALEX = "https://api.openalex.org/works"

TITLE_MATCH = 0.9  # same work
TITLE_NEAR = 0.6  # probably the work, but the title is garbled


def _crossref_record(item: dict[str, Any]) -> CitationRecord:
    title = " ".join(item.get("title") or []) or "(untitled)"
    year = None
    for field in ("published-print", "published-online", "issued", "created"):
        parts = (item.get(field) or {}).get("date-parts") or [[None]]
        if parts and parts[0] and parts[0][0]:
            year = int(parts[0][0])
            break
    authors = [a.get("family") or a.get("name") or "" for a in item.get("author") or []]
    doi = (item.get("DOI") or "").lower() or None
    return CitationRecord(
        title=title,
        year=year,
        authors=[a for a in authors if a],
        doi=doi,
        url=f"https://doi.org/{doi}" if doi else item.get("URL"),
        source="Crossref",
    )


def _openalex_record(item: dict[str, Any]) -> CitationRecord:
    authors = []
    for a in item.get("authorships") or []:
        name = (a.get("author") or {}).get("display_name") or a.get("raw_author_name") or ""
        if name:
            authors.append(name.split()[-1])
    doi = (item.get("doi") or "").replace("https://doi.org/", "").lower() or None
    return CitationRecord(
        title=item.get("display_name") or item.get("title") or "(untitled)",
        year=item.get("publication_year"),
        authors=authors,
        doi=doi,
        url=f"https://doi.org/{doi}" if doi else item.get("id"),
        source="OpenAlex",
    )


def _surname_match(claimed: list[str], actual: list[str]) -> bool:
    if not claimed or not actual:
        return True
    actual_norm = {_fold(a) for a in actual}
    return _fold(claimed[0]) in actual_norm or any(_fold(c) in actual_norm for c in claimed)


def _fold(name: str) -> str:
    return re.sub(r"[^a-z]", "", normalize(name).lower())


def compare(citation: Citation, records: list[CitationRecord]) -> tuple[list[str], CitationRecord]:
    """List what the citation gets wrong compared with the best record(s) of the same work."""
    best = records[0]
    mismatches: list[str] = []
    if citation.year is not None:
        known_years = {r.year for r in records if r.year}
        if known_years and citation.year not in known_years:
            mismatches.append(f"Year given as {citation.year}; indexed as {min(known_years)}")
    if citation.authors:
        all_authors = [a for r in records for a in r.authors]
        if not _surname_match(citation.authors, all_authors):
            lead = ", ".join(best.authors[:3]) + (" et al." if len(best.authors) > 3 else "")
            mismatches.append(f"Author {citation.authors[0]} not on the paper (authors: {lead or 'unknown'})")
    if citation.title and similarity(citation.title, best.title) < TITLE_MATCH:
        mismatches.append(f"Title differs from the indexed title “{best.title}”")
    return mismatches, best


async def _by_doi(fetcher: Fetcher, doi: str) -> tuple[list[CitationRecord], bool, bool]:
    """Returns (records, definitely_missing, unavailable)."""
    cr = await fetcher.get_json(f"{CROSSREF}/{quote(doi, safe='/')}")
    records: list[CitationRecord] = []
    if cr.ok and isinstance(cr.data, dict) and cr.data.get("message"):
        records.append(_crossref_record(cr.data["message"]))
    oa = await fetcher.get_json(f"{OPENALEX}/doi:{quote(doi, safe='/')}")
    if oa.ok and isinstance(oa.data, dict) and oa.data.get("id"):
        records.append(_openalex_record(oa.data))
    missing = not records and cr.not_found and oa.not_found
    unavailable = not records and (cr.unavailable or oa.unavailable)
    return records, missing, unavailable


async def _by_title(fetcher: Fetcher, citation: Citation) -> tuple[list[CitationRecord], bool]:
    """Search both indexes by title. Returns (candidates sorted by similarity, unavailable)."""
    assert citation.title
    query = citation.title
    cr = await fetcher.get_json(CROSSREF, {"query.bibliographic": query, "rows": "5"})
    oa = await fetcher.get_json(OPENALEX, {"search": query, "per-page": "5"})
    candidates: list[CitationRecord] = []
    if cr.ok and isinstance(cr.data, dict):
        candidates += [_crossref_record(i) for i in cr.data.get("message", {}).get("items", [])]
    if oa.ok and isinstance(oa.data, dict):
        candidates += [_openalex_record(i) for i in oa.data.get("results", [])]
    candidates.sort(key=lambda r: similarity(citation.title or "", r.title), reverse=True)
    unavailable = not candidates and (cr.unavailable and oa.unavailable)
    return candidates, unavailable


def _same_work(title: str, records: list[CitationRecord]) -> list[CitationRecord]:
    best = similarity(title, records[0].title)
    return [r for r in records if similarity(title, r.title) >= min(best, TITLE_MATCH) - 1e-9]


async def verify_citation(fetcher: Fetcher, citation: Citation) -> CitationResult:
    if citation.kind is CitationKind.URL and not citation.doi:
        return await _verify_url(fetcher, citation)

    doi_missing = False
    if citation.doi:
        records, doi_missing, unavailable = await _by_doi(fetcher, citation.doi)
        if records:
            mismatches, best = compare(citation, records)
            if mismatches:
                return CitationResult(
                    citation=citation,
                    status=CitationStatus.MISMATCHED,
                    match=best,
                    mismatches=mismatches,
                    reason="The DOI exists, but the details in the text do not match it.",
                )
            return CitationResult(
                citation=citation,
                status=CitationStatus.REAL,
                match=best,
                reason=f"DOI resolves in {best.source} to “{best.title}” ({best.year or 'n.d.'}).",
            )
        if doi_missing and not citation.title:
            return CitationResult(
                citation=citation,
                status=CitationStatus.FABRICATED,
                reason="Neither Crossref nor OpenAlex has any record of this DOI.",
            )
        if unavailable and not citation.title:
            return CitationResult(
                citation=citation,
                status=CitationStatus.UNVERIFIABLE,
                reason="Source unavailable: could not reach Crossref or OpenAlex.",
            )

    if citation.title:
        candidates, unavailable = await _by_title(fetcher, citation)
        if unavailable:
            return CitationResult(
                citation=citation,
                status=CitationStatus.UNVERIFIABLE,
                reason="Source unavailable: could not reach Crossref or OpenAlex.",
            )
        best_score = similarity(citation.title, candidates[0].title) if candidates else 0.0
        if best_score >= TITLE_MATCH:
            same = _same_work(citation.title, candidates)
            mismatches, best = compare(citation, same)
            if doi_missing:  # the title is real but the DOI attached to it is not
                mismatches.insert(0, f"DOI {citation.doi} does not exist; the real DOI is {best.doi or 'unknown'}")
            if mismatches:
                return CitationResult(
                    citation=citation,
                    status=CitationStatus.MISMATCHED,
                    match=best,
                    mismatches=mismatches,
                    reason="The work exists, but the citation gets details wrong.",
                )
            return CitationResult(
                citation=citation,
                status=CitationStatus.REAL,
                match=best,
                reason=f"Found in {best.source}: “{best.title}” ({best.year or 'n.d.'}).",
            )
        if best_score >= TITLE_NEAR:
            best = candidates[0]
            mismatches, _ = compare(citation, [best])
            return CitationResult(
                citation=citation,
                status=CitationStatus.MISMATCHED,
                match=best,
                mismatches=mismatches,
                reason="Closest indexed work has a similar but different title. Treat with caution.",
            )
        reason = "No work with this title exists in Crossref or OpenAlex."
        if doi_missing:
            reason = "Neither the DOI nor the title exists in Crossref or OpenAlex."
        return CitationResult(citation=citation, status=CitationStatus.FABRICATED, reason=reason)

    return CitationResult(
        citation=citation,
        status=CitationStatus.UNVERIFIABLE,
        reason="Author and year only: there is no title or DOI to look up.",
    )


async def _verify_url(fetcher: Fetcher, citation: Citation) -> CitationResult:
    assert citation.url
    result = await fetcher.head(citation.url)
    if result.ok:
        return CitationResult(citation=citation, status=CitationStatus.REAL, reason="The link resolves.")
    if result.not_found:
        return CitationResult(
            citation=citation, status=CitationStatus.FABRICATED, reason="The link returns 404 Not Found."
        )
    return CitationResult(
        citation=citation,
        status=CitationStatus.UNVERIFIABLE,
        reason=f"Source unavailable: the link could not be checked ({result.error or 'no response'}).",
    )
