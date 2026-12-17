# Receipts

**An auditor for AI-written answers.** Paste a ChatGPT answer or an AI essay. Receipts splits it into atomic factual claims, checks each one against Wikipedia, verifies every reference against Crossref and OpenAlex, and hands back the text marked up like a careful reviewer would: green for supported, red for contradicted, grey for unverifiable, with a receipt for every verdict.

![Receipts, light theme: a chatbot answer with a wrong date and a fabricated paper](docs/screenshot-light.jpg)

<details>
<summary>Dark theme</summary>

![Receipts, dark theme](docs/screenshot-dark.jpg)

</details>

> Demo GIF: `docs/demo.gif` (placeholder, record with any screen recorder: load the *Space race overview* example, press ⌘↵, click the red highlight).

---

## The problem

LLMs are fluent and wrong in the same breath. The two failure modes that do the most damage are also the easiest to miss on a quick read:

1. **Confident factual errors**: the right event with the wrong year, the right mountain with the wrong height.
2. **Fabricated references**: plausible authors, a plausible title, a DOI that resolves to nothing.

Reviewers catch these by checking claims one at a time. Receipts automates that loop and, crucially, **shows its work**: every verdict comes with the evidence sentence, the source link and a one-line reason, so a person can confirm or overrule it in seconds.

## What it does

| Step | What happens |
| --- | --- |
| **Extract** | Sentence splitting with exact character offsets, then claim extraction. Compound sentences are split into atomic clauses; opinions, hedges ("arguably", "may"), questions and chatbot framing ("Sure! Here's…") are set aside with a stated reason, not judged. Pronoun claims ("Its elevation is…") inherit their subject. |
| **Retrieve** | One MediaWiki API call per query returns the top articles with their lead sections; sentences are ranked by term overlap and shared figures. |
| **Judge** | A pluggable verifier returns *Supported / Contradicted / Unverifiable* with evidence, reason and confidence. |
| **References** | DOIs, URLs and author-year citations (`Vaswani et al. (2017), "Attention Is All You Need"`, `(Devlin et al., 2019)`, reference-list style) are checked against Crossref and OpenAlex: *Real / Fabricated / Mismatched* (exists, but wrong year, authors or title), or *Unverifiable* if the indexes are unreachable. |
| **Score** | A 0-100 trust score and a plain-language summary. |

Results stream to the browser over Server-Sent Events, so claims light up one by one as they are checked.

## Quick start

> Full step-by-step setup (Windows too, offline demo, connecting an optional LLM, troubleshooting) is in **[SETUP.md](SETUP.md)**.

```bash
git clone <this repo> receipts && cd receipts
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

python -m receipts serve --port 8101      # open http://127.0.0.1:8101
```

Pick an example and press **Audit text**. Examples use **recorded sources** by default, so the demo works with no internet connection and gives the same result every time. Switch to **Live sources** to audit anything you paste.

Other entry points:

```bash
python -m receipts serve --offline              # every request answered from the recorded fixtures
python -m receipts check --example space-race --sources demo
pbpaste | python -m receipts check              # audit the clipboard (macOS) against live sources
python -m receipts check answer.txt --json      # full machine-readable report
python -m receipts record-fixtures              # re-record the offline demo data (needs internet)
```

### API

| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/api/audit` | `{"text": "...", "sources": "live" \| "demo"}` → full `Report` JSON |
| `POST` | `/api/audit/stream` | Same body; `text/event-stream` of `start`, `claim`, `citation`, `done` events |
| `GET` | `/api/examples` | Built-in examples |
| `GET` | `/api/health` | Status and the active judge |
| `GET` | `/api/docs` | OpenAPI docs |

```bash
curl -s localhost:8101/api/audit -H 'content-type: application/json' \
  -d '{"text": "Apollo 11 landed on the Moon in 1968.", "sources": "live"}' | jq '.claims[0] | {verdict, reason}'
```

## Choosing a judge

The verifier is pluggable. Selection is by environment variable (`RECEIPTS_JUDGE=auto|heuristic|llm`, default `auto`):

| Judge | When it is used | Notes |
| --- | --- | --- |
| **Heuristic** (default) | Nothing configured | Offline and deterministic. Compares years exactly and quantities within 0.5% (rounding) in the same unit (`8,849 metres` vs `8,848.86 m` passes; `7,849` does not). Only calls *Contradicted* when a passage is clearly about the same thing. |
| **Optional LLM judge** | `RECEIPTS_LLM_BASE_URL` and `RECEIPTS_LLM_MODEL` are set (`RECEIPTS_LLM_API_KEY` optional) | Any OpenAI-compatible `/chat/completions` server: vLLM, Ollama, LM Studio or a hosted API. JSON-mode output. |

```bash
export RECEIPTS_LLM_BASE_URL=http://localhost:11434/v1   # e.g. a local Ollama server
export RECEIPTS_LLM_MODEL=llama3.1
python -m receipts serve --port 8101
```

The LLM judge only sees the retrieved passages and is told not to use outside knowledge, which keeps verdicts grounded and auditable. Its output goes through a tolerant parser (code fences, prose around the JSON, `"Contradicted"`, `"refuted"`, `90` vs `0.9`). If a model call fails or returns something unusable, that claim falls back to the heuristic verdict and says so: an audit never fails because a model did.

## How it works

```mermaid
flowchart LR
    A[Pasted text] --> B[Claim extractor<br/>sentences, clauses, offsets]
    A --> C[Citation finder<br/>DOI, URL, author-year]
    B --> D[Wikipedia retrieval<br/>search + lead extracts]
    D --> E{Judge}
    E -->|default| E1[Heuristic<br/>dates, numbers, entities]
    E -->|RECEIPTS_LLM_*| E3[Optional LLM judge<br/>OpenAI-compatible]
    C --> F[Crossref + OpenAlex<br/>DOI lookup, title search]
    E1 & E3 --> G[Claim verdicts]
    F --> H[Reference statuses]
    G & H --> I[Trust score + summary]
    I --> J[(SSE stream)] --> K[Marked-up document UI]

    subgraph HTTP layer
        D
        F
        L[(SQLite cache)]
    end
    D -.-> L
    F -.-> L
```

```
receipts/
  claims.py        sentence + claim extraction with exact offsets
  citations.py     DOI / URL / author-year detection
  sources/         wikipedia.py (retrieval), scholarly.py (Crossref + OpenAlex)
  judges/          heuristic.py, llm.py (optional OpenAI-compatible LLM judge), shared protocol
  pipeline.py      async orchestration, streams events as results complete
  scoring.py       trust score, grade, summary
  http.py          cached, retrying, never-raising fetcher; fixture record/replay transports
  cache.py         SQLite response cache
  server.py        FastAPI app (JSON, SSE, static UI)
  static/          index.html, app.css, app.js (no build step)
  fixtures/        recorded HTTP responses for the offline demo
```

## Design decisions

- **Evidence first, verdict second.** A fact-checker that cannot show its evidence is just another model to trust. Every claim result carries the passage, the source URL and a reason a human can check. This mirrors how I would want an LLM-as-judge in an evaluation pipeline to behave: grounded, inspectable, and easy to overrule.
- **Conservative by construction.** False alarms cost more trust than misses, so *Contradicted* requires a strongly on-topic passage stating a different year or a different quantity in the same unit. Everything else stays *Unverifiable*, which the score treats as partial credit, not failure.
- **Graceful degradation everywhere.** The fetcher never raises: timeouts, DNS failures and 5xx responses become `FetchResult(ok=False)`, and a claim becomes *Unverifiable: source unavailable*. 429s are retried with backoff (Wikipedia rate limits bursts). Malformed index payloads cannot sink an audit.
- **Deterministic demo and tests.** The same `httpx` transport seam powers three things: live requests, a `RecordingTransport` that captures responses, and a `FixtureTransport` that replays them. The demo is reproducible offline, and a test asserts that every request the examples make is in the fixture.
- **Cache what is stable.** Only `200` and `404` responses are cached (a missing DOI is a meaningful answer); errors are never cached. Default location: `~/.cache/receipts/http.sqlite` (override with `RECEIPTS_CACHE`).
- **Polite API use.** A generic `User-Agent: receipts/1.0`, no personal contact details, bounded concurrency.
- **Rule-based extraction on purpose.** It keeps exact character offsets for highlighting, runs in microseconds, and every skip has a human-readable reason. An LLM extractor would be a drop-in upgrade behind the same interface.
- **UI as an annotated document, not a dashboard.** The output is the user's own text with reviewer marks. The score is deliberately understated; the receipts are the product.

### Interface details

- Plain HTML, CSS and JS served by FastAPI. No build step, no framework.
- **Light and dark themes.** Light is warm off-white paper; dark is warm dark paper, never pure black, with verdict colours re-tuned for contrast on dark. Every text colour meets WCAG AA (4.5:1) on both page and card backgrounds. The theme follows `prefers-color-scheme` by default; a light / dark / system toggle in the header persists the choice in `localStorage`, and a tiny inline script in `<head>` resolves the theme before first paint, so there is no flash of the wrong theme. Everything is driven by CSS custom properties.
- Newsreader for headings and the document, Inter for interface text, with system fallbacks.
- Keyboard: `⌘/Ctrl + Enter` to audit, `J` / `K` to move between claims, `Enter` / `Space` to open a receipt, `Esc` to close the sheet on small screens; visible focus rings throughout; focus is trapped in the mobile bottom sheet.
- Responsive: side panel on desktop, bottom sheet below 1020px.
- Motion is short, eased and interruptible; `prefers-reduced-motion` turns it off. Tabular numerals keep live counters from shifting.

## Tests

```bash
pytest              # 79 tests, no network access (every HTTP call goes through httpx.MockTransport or recorded fixtures)
ruff check . && ruff format --check .
```

Coverage by area: text utilities, sentence/claim extraction (offsets, abbreviations, hedges, pronouns), citation detection, the heuristic judge (support, date and quantity contradictions, rounding, off-topic passages, negation), Crossref/OpenAlex verification (real, fabricated, mismatched, unreachable, dead links), the HTTP layer (cache, TTL, retries, record/replay), the optional LLM judge (request shape, tolerant parsing, error and bad-output fallback, judge selection), the pipeline (end to end, streaming order, network outage), the API (demo examples end to end, SSE, validation, offline mode) and fixture completeness.

CI runs lint and tests on Python 3.11, 3.12 and 3.13 (`.github/workflows/ci.yml`).

## Limitations

- The heuristic judge reads lead sections only and works best on dates and figures. Claims about relationships ("X influenced Y") usually come back *Unverifiable* unless you enable the optional LLM judge.
- Year matching is literal: a passage that mentions both the start and end year of a project will support either.
- Author-year citations with no title or DOI cannot be verified and are reported as such.
- English Wikipedia only.

## License

MIT. See [LICENSE](LICENSE).
