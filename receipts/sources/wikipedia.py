"""Evidence retrieval from Wikipedia (MediaWiki Action API, no key required).

One request per query: ``generator=search`` returns the top articles together
with their plain-text lead sections, which are dense with the dates and
figures AI answers most often get wrong.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..http import Fetcher
from ..models import Claim, Passage
from ..text import STOPWORDS, Quantity, content_terms, entities, figures_close, normalize, quantities

API = "https://en.wikipedia.org/w/api.php"


@dataclass
class Article:
    title: str
    url: str
    extract: str


@dataclass
class Retrieval:
    passages: list[Passage]
    unavailable: bool = False
    error: str | None = None


def build_queries(claim: Claim) -> list[str]:
    """Search queries, most specific first."""
    text = normalize(claim.text)
    ents = entities(text)
    if claim.subject and (not ents or re.match(r"(?i)^(it|he|she|they|this|its|his|her|their)\b", text)):
        ents = [claim.subject, *[e for e in ents if e != claim.subject]]
    terms = [t for t in re.findall(r"[A-Za-z][A-Za-z\-]+", text) if t.lower() not in STOPWORDS]
    queries: list[str] = []
    if ents:
        queries.append(" ".join(ents[:3]))
    lead = ents[0] if ents else ""
    keywords = [t for t in terms if t.lower() not in lead.lower()]
    keyword_query = " ".join([lead, *keywords[:6]]).strip()
    if keyword_query and keyword_query not in queries:
        queries.append(keyword_query)
    return queries[:2] or [text[:120]]


async def search(fetcher: Fetcher, query: str, limit: int = 3) -> tuple[list[Article], str | None]:
    result = await fetcher.get_json(
        API,
        {
            "action": "query",
            "format": "json",
            "formatversion": "2",
            "generator": "search",
            "gsrsearch": query,
            "gsrlimit": str(limit),
            "prop": "extracts|info",
            "exintro": "1",
            "explaintext": "1",
            "exlimit": str(limit),
            "inprop": "url",
            "redirects": "1",
        },
    )
    if not result.ok:
        return [], result.error or f"HTTP {result.status}"
    pages = (result.data or {}).get("query", {}).get("pages", [])
    pages = sorted(pages, key=lambda p: p.get("index", 99))
    articles = [
        Article(
            title=p.get("title", ""),
            url=p.get("fullurl") or _page_url(p.get("title", "")),
            extract=p.get("extract") or "",
        )
        for p in pages
        if p.get("extract")
    ]
    return articles, None


def _page_url(title: str) -> str:
    return "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")


_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"(])")


def passages_for(claim: Claim, articles: list[Article], top_k: int = 4) -> list[Passage]:
    """Rank sentences (with a neighbour for context) by overlap with the claim."""
    claim_terms = content_terms(claim.text)
    if claim.subject:
        claim_terms |= content_terms(claim.subject)
    claim_qs = quantities(claim.text)
    scored: list[Passage] = []
    for rank, article in enumerate(articles):
        title_terms = content_terms(article.title)
        sentences = [s.strip() for s in _SENT_SPLIT.split(normalize(article.extract)) if s.strip()]
        for i, sentence in enumerate(sentences):
            s_terms = content_terms(sentence) | title_terms
            if not claim_terms:
                continue
            overlap = len(claim_terms & s_terms) / len(claim_terms)
            number_bonus = 0.25 if _shares_figure(claim_qs, quantities(sentence)) else 0.0
            score = overlap + number_bonus - 0.05 * rank
            window = sentence if len(sentence) > 60 or i + 1 >= len(sentences) else f"{sentence} {sentences[i + 1]}"
            scored.append(
                Passage(text=window, source_title=article.title, source_url=article.url, score=round(score, 3))
            )
    scored.sort(key=lambda p: p.score, reverse=True)
    seen: set[str] = set()
    unique: list[Passage] = []
    for p in scored:
        if p.text in seen:
            continue
        seen.add(p.text)
        unique.append(p)
        if len(unique) >= top_k:
            break
    return unique


def _shares_figure(claim_qs: list[Quantity], passage_qs: list[Quantity]) -> bool:
    """Years must match exactly; other figures may differ by rounding (8,849 vs 8,848.86)."""
    for c in claim_qs:
        for p in passage_qs:
            if c.is_year and p.is_year and c.value == p.value:
                return True
            if not c.is_year and not p.is_year and figures_close(c.value, p.value):
                return True
    return False


async def retrieve(fetcher: Fetcher, claim: Claim) -> Retrieval:
    articles: list[Article] = []
    errors: list[str] = []
    for query in build_queries(claim):
        found, error = await search(fetcher, query)
        if error:
            errors.append(error)
            continue
        for a in found:
            if all(a.title != b.title for b in articles):
                articles.append(a)
        best = passages_for(claim, found, top_k=1)
        if best and best[0].score >= 0.6:
            break
    if not articles and errors:
        return Retrieval(passages=[], unavailable=True, error=errors[0])
    return Retrieval(passages=passages_for(claim, articles))
