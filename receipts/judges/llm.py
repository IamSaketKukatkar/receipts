"""Optional LLM judge: any OpenAI-compatible chat-completions endpoint.

It asks for a strict JSON object and uses a tolerant parser. If the
model call fails, refuses, or returns something unparseable, the judge falls
back to the heuristic verdict and says so, so an audit never fails because a
model did.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError

from ..models import Claim, Judgment, Passage, Verdict
from .heuristic import judge_claim

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a meticulous fact-checker. You receive one factual claim taken \
from an AI-written answer and a numbered list of evidence passages from Wikipedia.

Decide using ONLY the passages:
- "supported": a passage states the claim's facts (allow paraphrase and rounding).
- "contradicted": a passage about the same subject states something incompatible \
(a different date, number, person or place).
- "unverifiable": the passages do not settle it either way.

Do not use outside knowledge. Respond with JSON only."""

VERDICT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["supported", "contradicted", "unverifiable"]},
        "evidence_index": {"type": "integer", "description": "1-based passage number, or 0 if none"},
        "reason": {"type": "string", "description": "One short sentence a reader can check."},
        "confidence": {"type": "number"},
    },
    "required": ["verdict", "evidence_index", "reason", "confidence"],
    "additionalProperties": False,
}


class LLMVerdict(BaseModel):
    verdict: Verdict
    evidence_index: int = 0
    reason: str = Field(min_length=1)
    confidence: float = 0.6


def build_user_prompt(claim: Claim, passages: list[Passage]) -> str:
    lines = [f"Claim: {claim.text}"]
    if claim.subject and claim.subject.lower() not in claim.text.lower():
        lines.append(f"(The claim is about: {claim.subject})")
    lines.append("")
    lines.append("Passages:")
    for i, p in enumerate(passages, start=1):
        lines.append(f"[{i}] ({p.source_title}) {p.text}")
    lines.append("")
    lines.append('Return {"verdict", "evidence_index", "reason", "confidence"}.')
    return "\n".join(lines)


def parse_verdict(raw: str) -> LLMVerdict:
    """Parse model output into a verdict. Tolerates code fences, prose around the JSON,
    capitalised verdicts and confidence given as a percentage."""
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("no JSON object in model output")
        text = text[start : end + 1]
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("model output is not a JSON object")
    verdict = str(data.get("verdict", "")).strip().lower()
    aliases = {
        "true": "supported",
        "false": "contradicted",
        "refuted": "contradicted",
        "not enough info": "unverifiable",
    }
    data["verdict"] = aliases.get(verdict, verdict)
    conf = data.get("confidence", 0.6)
    try:
        conf = float(conf)
    except (TypeError, ValueError):
        conf = 0.6
    data["confidence"] = max(0.0, min(1.0, conf / 100 if conf > 1 else conf))
    try:
        data["evidence_index"] = int(data.get("evidence_index") or 0)
    except (TypeError, ValueError):
        data["evidence_index"] = 0
    return LLMVerdict.model_validate(data)


def to_judgment(parsed: LLMVerdict, passages: list[Passage]) -> Judgment:
    evidence = passages[parsed.evidence_index - 1] if 1 <= parsed.evidence_index <= len(passages) else None
    if evidence is None and parsed.verdict is not Verdict.UNVERIFIABLE and passages:
        evidence = passages[0]
    return Judgment(verdict=parsed.verdict, reason=parsed.reason, evidence=evidence, confidence=parsed.confidence)


class _LLMJudge:
    name = "llm"

    async def complete(self, claim: Claim, passages: list[Passage]) -> str:  # pragma: no cover - abstract
        raise NotImplementedError

    async def judge(self, claim: Claim, passages: list[Passage]) -> Judgment:
        if not passages:
            return judge_claim(claim, passages)
        try:
            raw = await self.complete(claim, passages)
            return to_judgment(parse_verdict(raw), passages)
        except (ValueError, ValidationError, json.JSONDecodeError) as exc:
            log.warning("%s returned unusable output (%s); using heuristic", self.name, exc)
        except Exception as exc:  # network, auth, rate limits: never fail the audit
            log.warning("%s call failed (%s); using heuristic", self.name, type(exc).__name__)
        fallback = judge_claim(claim, passages)
        fallback.reason = f"{fallback.reason} (Model unavailable; checked offline.)"
        return fallback


class OpenAICompatibleJudge(_LLMJudge):
    """Any server that speaks the OpenAI chat-completions protocol (vLLM, Ollama, LM Studio, ...)."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.name = f"llm ({model})"
        headers = {"User-Agent": "receipts/1.0"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        self._client = httpx.AsyncClient(transport=transport, timeout=60.0, headers=headers)

    async def complete(self, claim: Claim, passages: list[Passage]) -> str:
        response = await self._client.post(
            f"{self.base_url}/chat/completions",
            json={
                "model": self.model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": build_user_prompt(claim, passages)},
                ],
            },
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]


def judge_from_env(env: dict[str, str] | None = None) -> Any:
    """Pick a judge: RECEIPTS_JUDGE=heuristic|llm|auto (default auto).

    The optional LLM judge is used when RECEIPTS_LLM_BASE_URL and RECEIPTS_LLM_MODEL are set.
    """
    from .heuristic import HeuristicJudge

    env = dict(os.environ if env is None else env)
    choice = env.get("RECEIPTS_JUDGE", "auto").lower()
    base_url = env.get("RECEIPTS_LLM_BASE_URL")
    model = env.get("RECEIPTS_LLM_MODEL")
    if choice in ("llm", "auto") and base_url and model:
        return OpenAICompatibleJudge(base_url=base_url, model=model, api_key=env.get("RECEIPTS_LLM_API_KEY"))
    return HeuristicJudge()
