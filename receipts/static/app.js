// Receipts UI: vanilla JS, no build step.
// Streams audit events over SSE (fetch + ReadableStream) and marks up the text as results arrive.

const $ = (sel) => document.querySelector(sel);

const els = {
  composeView: $("#compose-view"),
  resultsView: $("#results-view"),
  form: $("#compose-form"),
  input: $("#input-text"),
  charCount: $("#char-count"),
  auditButton: $("#audit-button"),
  examples: $("#examples-list"),
  back: $("#back-button"),
  sourcesNote: $("#sources-note"),
  judgeName: $("#judge-name"),
  scoreNumber: $("#score-number"),
  scoreGrade: $("#score-grade"),
  scoreSummary: $("#score-summary"),
  progress: $("#progress"),
  progressBar: $("#progress-bar"),
  counts: {
    supported: $("#count-supported"),
    contradicted: $("#count-contradicted"),
    unverifiable: $("#count-unverifiable"),
    references: $("#count-references"),
  },
  doc: $("#document-body"),
  references: $("#references"),
  referencesList: $("#references-list"),
  skipped: $("#skipped"),
  skippedSummary: $("#skipped-summary"),
  skippedList: $("#skipped-list"),
  panel: $("#panel"),
  panelContent: $("#panel-content"),
  panelScrim: $("#panel-scrim"),
  prev: $("#prev-claim"),
  next: $("#next-claim"),
  close: $("#close-panel"),
  toast: $("#toast"),
};

const VERDICT_LABEL = {
  supported: "Supported",
  contradicted: "Contradicted",
  unverifiable: "Unverifiable",
  real: "Real",
  fabricated: "Fabricated",
  mismatched: "Mismatched",
  pending: "Checking",
};

const isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
const narrow = window.matchMedia("(max-width: 1020px)");

const state = {
  items: [], // ordered: claims then references; {kind, id, data, result}
  byId: new Map(),
  selected: null,
  total: 0,
  done: 0,
  controller: null,
  example: null,
  text: "",
};

// ------------------------------------------------------------------ helpers

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function host(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

function showToast(message) {
  els.toast.textContent = message;
  els.toast.hidden = false;
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => (els.toast.hidden = true), 5000);
}

const ICON_EXTERNAL = '<svg viewBox="0 0 16 16" class="icon" aria-hidden="true"><path d="M9.5 3.5h3v3M12.5 3.5 7.5 8.5M11 9.5v3h-7.5v-7.5h3"/></svg>';

// ------------------------------------------------------------------ compose

function updateCount() {
  const n = els.input.value.length;
  els.charCount.textContent = `${n.toLocaleString()} / 20,000`;
}

els.input.addEventListener("input", () => {
  updateCount();
  if (state.example && els.input.value !== state.example.text) state.example = null;
});

document.querySelectorAll(".kbd__mod").forEach((k) => (k.textContent = isMac ? "⌘" : "Ctrl "));

els.input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
    e.preventDefault();
    els.form.requestSubmit();
  }
});

els.form.addEventListener("submit", (e) => {
  e.preventDefault();
  const text = els.input.value.trim();
  if (!text) {
    els.input.focus();
    showToast("Paste some AI-written text first.");
    return;
  }
  const sources = els.form.querySelector('input[name="sources"]:checked').value;
  startAudit(text, sources);
});

async function loadExamples() {
  try {
    const res = await fetch("/api/examples");
    const examples = await res.json();
    els.examples.innerHTML = "";
    for (const ex of examples) {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "example-card";
      btn.innerHTML = `<span class="example-card__title">${escapeHtml(ex.title)}</span><span class="example-card__blurb">${escapeHtml(ex.blurb)}</span>`;
      btn.addEventListener("click", () => {
        state.example = ex;
        els.input.value = ex.text;
        updateCount();
        // Examples default to recorded sources so the demo works offline and is reproducible.
        els.form.querySelector('input[name="sources"][value="demo"]').checked = true;
        els.input.focus();
        els.input.setSelectionRange(0, 0);
        els.input.scrollTop = 0;
      });
      li.append(btn);
      els.examples.append(li);
    }
  } catch {
    els.examples.innerHTML = "";
  }
}

async function loadHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    els.judgeName.textContent = data.judge;
    if (data.offline) {
      els.form.querySelector('input[name="sources"][value="demo"]').checked = true;
      els.form.querySelector('input[name="sources"][value="live"]').disabled = true;
    }
  } catch {
    els.judgeName.textContent = "unavailable";
  }
}

// ------------------------------------------------------------------ audit flow

async function startAudit(text, sources) {
  state.controller?.abort();
  const controller = new AbortController();
  state.controller = controller;
  els.auditButton.disabled = true;

  resetResults();
  state.text = text;
  showView("results");
  els.sourcesNote.textContent = sources === "demo" ? "Using recorded sources (works offline)" : "Using live sources";

  try {
    const res = await fetch("/api/audit/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify({ text, sources }),
      signal: controller.signal,
    });
    if (!res.ok || !res.body) {
      const detail = await res.json().catch(() => ({}));
      throw new Error(detail?.detail?.[0]?.msg || `Request failed (${res.status})`);
    }
    await readEvents(res.body, handleEvent);
  } catch (err) {
    if (err.name === "AbortError") return;
    showToast(`The audit could not finish: ${err.message}`);
    els.scoreGrade.textContent = "Audit interrupted";
    els.scoreSummary.textContent = "Some results may be missing. Try again in a moment.";
  } finally {
    if (state.controller === controller) els.auditButton.disabled = false;
  }
}

async function readEvents(stream, onEvent) {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buffer.indexOf("\n\n")) !== -1) {
      const chunk = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      const data = chunk
        .split("\n")
        .filter((l) => l.startsWith("data:"))
        .map((l) => l.slice(5).trimStart())
        .join("\n");
      if (data) onEvent(JSON.parse(data));
    }
  }
}

function handleEvent(event) {
  if (event.type === "start") onStart(event);
  else if (event.type === "claim") onResult("claim", event.result.claim.id, event.result);
  else if (event.type === "citation") onResult("citation", event.result.citation.id, event.result);
  else if (event.type === "done") onDone(event.report);
}

function resetResults() {
  state.items = [];
  state.byId.clear();
  state.selected = null;
  state.total = 0;
  state.done = 0;
  els.doc.innerHTML = "";
  els.referencesList.innerHTML = "";
  els.references.hidden = true;
  els.skipped.hidden = true;
  els.skipped.open = false;
  els.scoreNumber.textContent = "—";
  delete els.scoreNumber.dataset.band;
  els.scoreGrade.textContent = "Reading the text…";
  els.scoreSummary.textContent = "Splitting it into checkable claims.";
  els.progress.dataset.done = "false";
  setProgress(0);
  for (const el of Object.values(els.counts)) el.textContent = "0";
  renderEmptyPanel();
}

function onStart(event) {
  els.judgeName.textContent = event.judge;
  const claims = event.claims.map((c) => ({ kind: "claim", id: c.id, data: c, result: null }));
  const refs = event.citations.map((c) => ({ kind: "citation", id: c.id, data: c, result: null }));
  state.items = [...claims, ...refs];
  state.items.forEach((item) => state.byId.set(item.id, item));
  state.total = state.items.length;

  renderDocument(state.text, claims, refs, event.skipped);
  renderReferences(refs);
  renderSkipped(event.skipped);

  if (state.total === 0) {
    els.scoreGrade.textContent = "Nothing to check";
    els.scoreSummary.textContent = "No factual claims or references were found. Try text with dates, names or figures.";
  } else {
    els.scoreGrade.textContent = "Checking…";
    els.scoreSummary.textContent = progressLabel();
  }
}

function progressLabel() {
  return `Checked ${state.done} of ${state.total} ${state.total === 1 ? "item" : "items"}.`;
}

function setProgress(fraction) {
  els.progressBar.style.transform = `scaleX(${fraction})`;
  els.progress.setAttribute("aria-valuenow", String(Math.round(fraction * 100)));
}

function onResult(kind, id, result) {
  const item = state.byId.get(id);
  if (!item) return;
  item.result = result;
  state.done += 1;
  setProgress(state.total ? state.done / state.total : 1);
  els.scoreSummary.textContent = progressLabel();

  const verdict = kind === "claim" ? result.verdict : result.status;
  document.querySelectorAll(`[data-id="${id}"]`).forEach((el) => {
    el.dataset.state = "done";
    el.dataset.verdict = verdict;
    if (el.classList.contains("mark")) el.setAttribute("aria-label", `${VERDICT_LABEL[verdict]}: ${el.textContent}`);
  });
  const pill = document.querySelector(`[data-pill="${id}"]`);
  if (pill) {
    pill.dataset.status = verdict;
    pill.textContent = VERDICT_LABEL[verdict];
  }
  const reason = document.querySelector(`[data-reason="${id}"]`);
  if (reason) reason.textContent = result.reason;

  updateTally();
  if (state.selected === id) renderReceipt(item);
}

function updateTally() {
  const c = { supported: 0, contradicted: 0, unverifiable: 0, references: 0 };
  for (const item of state.items) {
    if (!item.result) continue;
    if (item.kind === "claim") c[item.result.verdict] += 1;
    else if (["fabricated", "mismatched"].includes(item.result.status)) c.references += 1;
  }
  for (const [k, v] of Object.entries(c)) els.counts[k].textContent = String(v);
}

function onDone(report) {
  setProgress(1);
  els.progress.dataset.done = "true";
  const score = report.trust_score;
  els.scoreNumber.textContent = score === null ? "—" : String(score);
  els.scoreNumber.dataset.band = score === null ? "" : score >= 80 ? "high" : score >= 50 ? "mid" : "low";
  els.scoreGrade.textContent = report.grade;
  els.scoreSummary.textContent = report.summary;
  // Open the first problem so the most useful receipt is one glance away (desktop only).
  if (!state.selected && !narrow.matches) {
    const firstProblem = state.items.find(
      (i) => i.result && (i.result.verdict === "contradicted" || ["fabricated", "mismatched"].includes(i.result.status)),
    );
    if (firstProblem) select(firstProblem.id, { focus: false });
  }
}

// ------------------------------------------------------------------ rendering

function renderDocument(text, claims, refs, skipped) {
  const spans = [
    ...claims.map((c) => ({ start: c.data.span.start, end: c.data.span.end, id: c.id, kind: "claim" })),
    ...refs.map((r) => ({ start: r.data.span.start, end: r.data.span.end, id: r.id, kind: "citation" })),
  ].sort((a, b) => a.start - b.start);

  const skippedSpans = skipped.map((s) => ({ start: s.span.start, end: s.span.end, reason: s.reason }));
  const frag = document.createDocumentFragment();
  let cursor = 0;

  const appendPlain = (from, to) => {
    // Plain text, with skipped sentences slightly muted so the checked claims stand out.
    let pos = from;
    for (const s of skippedSpans) {
      if (s.end <= pos || s.start >= to) continue;
      const a = Math.max(s.start, pos);
      const b = Math.min(s.end, to);
      if (a > pos) frag.append(text.slice(pos, a));
      const span = document.createElement("span");
      span.className = "skip-text";
      span.title = `Not checked: ${s.reason}`;
      span.textContent = text.slice(a, b);
      frag.append(span);
      pos = b;
    }
    if (pos < to) frag.append(text.slice(pos, to));
  };

  for (const s of spans) {
    if (s.start < cursor) continue; // overlapping spans: first wins
    appendPlain(cursor, s.start);
    const mark = document.createElement("span");
    mark.className = s.kind === "claim" ? "mark" : "mark mark--ref";
    mark.dataset.id = s.id;
    mark.dataset.state = "pending";
    mark.tabIndex = 0;
    mark.setAttribute("role", "button");
    mark.setAttribute("aria-label", `Checking: ${text.slice(s.start, s.end)}`);
    mark.textContent = text.slice(s.start, s.end);
    frag.append(mark);
    cursor = s.end;
  }
  appendPlain(cursor, text.length);
  els.doc.replaceChildren(frag);
}

function renderReferences(refs) {
  els.references.hidden = refs.length === 0;
  els.referencesList.innerHTML = "";
  for (const ref of refs) {
    const li = document.createElement("li");
    li.innerHTML = `
      <button type="button" class="reference" data-id="${ref.id}">
        <span class="pill" data-pill="${ref.id}" data-status="pending">Checking</span>
        <span>
          <span class="reference__raw">${escapeHtml(ref.data.raw)}</span>
          <span class="reference__reason" data-reason="${ref.id}">Looking up Crossref and OpenAlex…</span>
        </span>
      </button>`;
    els.referencesList.append(li);
  }
}

function renderSkipped(skipped) {
  els.skipped.hidden = skipped.length === 0;
  els.skippedSummary.textContent = `${skipped.length} ${skipped.length === 1 ? "sentence" : "sentences"} not checked`;
  els.skippedList.innerHTML = skipped
    .map((s) => `<li><span class="skipped__reason">${escapeHtml(s.reason)}</span><span class="skipped__text">${escapeHtml(s.text)}</span></li>`)
    .join("");
}

function renderEmptyPanel() {
  els.panelContent.innerHTML = `
    <div class="empty-receipt">
      <p class="empty-receipt__title">Select a highlighted passage to see its receipt: the verdict, the evidence and where it came from.</p>
      <ul>
        <li><span class="swatch swatch--supported"></span><span><strong>Supported.</strong> A source states the same fact.</span></li>
        <li><span class="swatch swatch--contradicted"></span><span><strong>Contradicted.</strong> A source on the same subject says otherwise.</span></li>
        <li><span class="swatch swatch--unverifiable"></span><span><strong>Unverifiable.</strong> No source settles it either way.</span></li>
      </ul>
    </div>`;
  updateNav();
}

function highlightEvidence(passage, claimText) {
  // Emphasise the numbers and years the verdict turned on.
  // Short numbers ("Apollo 11") are usually names, so only figures of 3+ characters are marked.
  const significant = (n) => n.length >= 3;
  const numbers = (claimText.match(/\d[\d,.]*/g) || []).map((n) => n.replace(/[.,]$/, "")).filter(significant);
  const passageNums = (passage.match(/\d[\d,.]*\d|\d/g) || []).filter(significant);
  let html = escapeHtml(passage);
  const targets = new Set([...passageNums, ...numbers]);
  for (const n of [...targets].sort((a, b) => b.length - a.length)) {
    if (!n) continue;
    const re = new RegExp(`(?<![\\d>])${n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\d<])`, "g");
    html = html.replace(re, `<mark>${n}</mark>`);
  }
  return html;
}

function renderReceipt(item) {
  const position = state.items.indexOf(item) + 1;
  const r = item.result;
  const verdict = r ? (item.kind === "claim" ? r.verdict : r.status) : "pending";
  const head = `
    <div class="receipt__top">
      <span class="pill" data-status="${verdict}">${VERDICT_LABEL[verdict]}</span>
      <span class="receipt__index">${item.kind === "claim" ? "Claim" : "Reference"} ${String(position).padStart(2, "0")} / ${String(state.items.length).padStart(2, "0")}</span>
    </div>`;

  let body = "";
  if (item.kind === "claim") {
    body += `<p class="receipt__claim" data-verdict="${verdict}">${escapeHtml(item.data.text)}</p>`;
    if (!r) {
      body += `<div class="receipt__section"><p class="receipt__reason">Searching Wikipedia for evidence…</p></div>`;
    } else {
      body += `<div class="receipt__section"><h4>Why</h4><p class="receipt__reason">${escapeHtml(r.reason)}</p></div>`;
      if (r.evidence) {
        body += `
          <div class="receipt__section">
            <h4>Evidence</h4>
            <blockquote class="evidence">${highlightEvidence(r.evidence.text, item.data.text)}</blockquote>
            <div class="evidence__source">
              <a href="${escapeHtml(r.evidence.source_url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(r.evidence.source_title)} ${ICON_EXTERNAL}</a>
              <span class="evidence__site">${escapeHtml(host(r.evidence.source_url))}</span>
            </div>
          </div>`;
      }
      body += `<div class="receipt__foot"><span>judge: ${escapeHtml(r.judge)}</span><span>confidence ${Math.round((r.confidence || 0) * 100)}%</span></div>`;
    }
  } else {
    const c = item.data;
    body += `<p class="receipt__claim" data-verdict="${verdict}">${escapeHtml(c.raw)}</p>`;
    if (!r) {
      body += `<div class="receipt__section"><p class="receipt__reason">Looking up Crossref and OpenAlex…</p></div>`;
    } else {
      body += `<div class="receipt__section"><h4>Finding</h4><p class="receipt__reason">${escapeHtml(r.reason)}</p></div>`;
      if (r.mismatches?.length) {
        body += `<div class="receipt__section"><h4>What does not match</h4><ul class="receipt__list">${r.mismatches.map((m) => `<li>${escapeHtml(m)}</li>`).join("")}</ul></div>`;
      }
      const claimed = [
        c.authors?.length ? ["Authors", c.authors.join(", ")] : null,
        c.year ? ["Year", c.year] : null,
        c.title ? ["Title", c.title] : null,
        c.doi ? ["DOI", c.doi] : null,
      ].filter(Boolean);
      if (claimed.length) {
        body += `<div class="receipt__section"><h4>As cited</h4><dl class="receipt__facts">${claimed.map(([k, v]) => `<dt>${k}</dt><dd>${escapeHtml(v)}</dd>`).join("")}</dl></div>`;
      }
      if (r.match) {
        const m = r.match;
        const facts = [
          ["Title", m.title],
          m.authors?.length ? ["Authors", m.authors.slice(0, 4).join(", ") + (m.authors.length > 4 ? " et al." : "")] : null,
          m.year ? ["Year", m.year] : null,
          m.doi ? ["DOI", m.doi] : null,
        ].filter(Boolean);
        body += `<div class="receipt__section"><h4>Indexed record</h4><dl class="receipt__facts">${facts.map(([k, v]) => `<dt>${k}</dt><dd>${escapeHtml(v)}</dd>`).join("")}</dl>
          ${m.url ? `<div class="evidence__source"><a href="${escapeHtml(m.url)}" target="_blank" rel="noopener noreferrer">Open in ${escapeHtml(m.source)} ${ICON_EXTERNAL}</a></div>` : ""}</div>`;
      }
      if (c.kind === "url" && c.url) {
        body += `<div class="evidence__source"><a href="${escapeHtml(c.url)}" target="_blank" rel="noopener noreferrer">Open link ${ICON_EXTERNAL}</a><span class="evidence__site">${escapeHtml(host(c.url))}</span></div>`;
      }
      body += `<div class="receipt__foot"><span>checked: Crossref, OpenAlex</span><span>${escapeHtml(c.kind.replace("_", "-"))}</span></div>`;
    }
  }
  els.panelContent.innerHTML = `<div class="receipt">${head}${body}</div>`;
  els.panelContent.scrollTop = 0;
  updateNav();
}

// ------------------------------------------------------------------ selection

function select(id, { focus = true } = {}) {
  const item = state.byId.get(id);
  if (!item) return;
  state.selected = id;
  document.querySelectorAll("[aria-current]").forEach((el) => el.removeAttribute("aria-current"));
  document.querySelectorAll(`[data-id="${id}"]`).forEach((el) => el.setAttribute("aria-current", "true"));
  const mark = els.doc.querySelector(`[data-id="${id}"]`);
  if (focus && mark && document.activeElement !== mark) {
    mark.focus({ preventScroll: true });
    mark.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }
  renderReceipt(item);
  if (narrow.matches) openSheet();
}

function step(delta) {
  if (!state.items.length) return;
  const idx = state.items.findIndex((i) => i.id === state.selected);
  const nextIdx = idx === -1 ? (delta > 0 ? 0 : state.items.length - 1) : idx + delta;
  if (nextIdx < 0 || nextIdx >= state.items.length) return;
  select(state.items[nextIdx].id);
}

function updateNav() {
  const idx = state.items.findIndex((i) => i.id === state.selected);
  els.prev.disabled = idx <= 0;
  els.next.disabled = state.items.length === 0 || idx === state.items.length - 1;
}

let lastFocus = null;
function openSheet() {
  if (els.panel.dataset.open === "true") return;
  lastFocus = document.activeElement;
  els.panel.dataset.open = "true";
  els.panel.setAttribute("role", "dialog");
  els.panel.setAttribute("aria-modal", "true");
  requestAnimationFrame(() => els.close.focus({ preventScroll: true }));
}
function closeSheet() {
  if (els.panel.dataset.open !== "true") return;
  els.panel.dataset.open = "false";
  els.panel.removeAttribute("role");
  els.panel.removeAttribute("aria-modal");
  lastFocus?.focus?.({ preventScroll: true });
}

els.doc.addEventListener("click", (e) => {
  const mark = e.target.closest(".mark");
  if (mark) select(mark.dataset.id, { focus: false });
});
els.doc.addEventListener("keydown", (e) => {
  const mark = e.target.closest(".mark");
  if (mark && (e.key === "Enter" || e.key === " ")) {
    e.preventDefault();
    select(mark.dataset.id, { focus: false });
  }
});
els.referencesList.addEventListener("click", (e) => {
  const btn = e.target.closest(".reference");
  if (btn) select(btn.dataset.id, { focus: false });
});
els.prev.addEventListener("click", () => step(-1));
els.next.addEventListener("click", () => step(1));
els.close.addEventListener("click", closeSheet);
els.panelScrim.addEventListener("click", closeSheet);

document.addEventListener("keydown", (e) => {
  if (els.resultsView.hidden) return;
  if (e.key === "Escape") {
    closeSheet();
    return;
  }
  if (e.target.closest("input, textarea") || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === "j" || (e.key === "ArrowDown" && e.target.closest(".mark"))) {
    e.preventDefault();
    step(1);
  } else if (e.key === "k" || (e.key === "ArrowUp" && e.target.closest(".mark"))) {
    e.preventDefault();
    step(-1);
  }
});

// Keep focus inside the bottom sheet while it is modal.
els.panel.addEventListener("keydown", (e) => {
  if (e.key !== "Tab" || els.panel.dataset.open !== "true") return;
  const focusables = [...els.panel.querySelectorAll("button:not([disabled]), a[href]")];
  if (!focusables.length) return;
  const first = focusables[0];
  const last = focusables[focusables.length - 1];
  if (e.shiftKey && document.activeElement === first) {
    e.preventDefault();
    last.focus();
  } else if (!e.shiftKey && document.activeElement === last) {
    e.preventDefault();
    first.focus();
  }
});

narrow.addEventListener("change", () => {
  if (!narrow.matches) closeSheet();
});

// ------------------------------------------------------------------ views

function showView(name) {
  const results = name === "results";
  els.composeView.hidden = results;
  els.resultsView.hidden = !results;
  window.scrollTo({ top: 0 });
  if (results) els.back.focus({ preventScroll: true });
}

els.back.addEventListener("click", () => {
  state.controller?.abort();
  els.auditButton.disabled = false;
  closeSheet();
  showView("compose");
  els.input.focus();
});

// ------------------------------------------------------------------ theme

const THEME_KEY = "receipts-theme";
const prefersDark = window.matchMedia("(prefers-color-scheme: dark)");

function applyTheme(pref, { animate = false } = {}) {
  const root = document.documentElement;
  const dark = pref === "dark" || (pref === "system" && prefersDark.matches);
  if (animate && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    root.classList.add("theme-transition");
    setTimeout(() => root.classList.remove("theme-transition"), 250);
  }
  root.dataset.theme = dark ? "dark" : "light";
  root.dataset.themePref = pref;
  document.querySelector('meta[name="theme-color"]').content = dark ? "#181612" : "#f5f1e8";
}

const initialPref = document.documentElement.dataset.themePref || "system";
const themeInput = document.querySelector(`#theme-toggle input[value="${initialPref}"]`);
if (themeInput) themeInput.checked = true;

document.querySelector("#theme-toggle").addEventListener("change", (e) => {
  const pref = e.target.value;
  try {
    localStorage.setItem(THEME_KEY, pref);
  } catch {
    // storage unavailable (private mode): the choice still applies for this visit
  }
  applyTheme(pref, { animate: true });
});

prefersDark.addEventListener("change", () => {
  if ((document.documentElement.dataset.themePref || "system") === "system") applyTheme("system", { animate: true });
});

updateCount();
loadExamples();
loadHealth();
