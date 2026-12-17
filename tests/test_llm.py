import json

import httpx
import pytest

from receipts.judges import HeuristicJudge, OpenAICompatibleJudge, judge_from_env
from receipts.judges.llm import parse_verdict
from receipts.models import Claim, Passage, Span, Verdict

CLAIM = Claim(id="c1", text="Apollo 11 landed on the Moon in 1968.", span=Span(start=0, end=37), sentence_index=0)
PASSAGES = [
    Passage(
        text="Apollo 11 (July 16-24, 1969) first landed humans on the Moon.", source_title="Apollo 11", source_url="u"
    )
]


@pytest.mark.parametrize(
    "raw",
    [
        '{"verdict": "contradicted", "evidence_index": 1, "reason": "Says 1969.", "confidence": 0.9}',
        'Sure:\n```json\n{"verdict": "Contradicted", "evidence_index": "1", '
        '"reason": "Says 1969.", "confidence": 90}\n```',
        'My answer is {"verdict": "refuted", "evidence_index": 1, "reason": "Says 1969.", "confidence": "0.9"} ok',
    ],
)
def test_parse_verdict_is_tolerant(raw):
    v = parse_verdict(raw)
    assert v.verdict is Verdict.CONTRADICTED
    assert v.evidence_index == 1
    assert v.confidence == pytest.approx(0.9)


@pytest.mark.parametrize("raw", ["no json here", '{"verdict": "maybe", "reason": "x"}', '{"verdict": "supported"}'])
def test_parse_verdict_rejects_garbage(raw):
    with pytest.raises(ValueError):
        parse_verdict(raw)


async def test_llm_judge_falls_back_to_heuristic_on_error():
    def boom(request):
        raise httpx.ConnectError("down")

    judge = OpenAICompatibleJudge("http://localhost:9/v1", model="m", transport=httpx.MockTransport(boom))
    judgment = await judge.judge(CLAIM, PASSAGES)
    assert judgment.verdict is Verdict.CONTRADICTED  # the heuristic still catches the wrong year
    assert "Model unavailable" in judgment.reason


async def test_llm_judge_falls_back_on_unparseable_output():
    reply = {"choices": [{"message": {"content": "I cannot decide."}}]}
    judge = OpenAICompatibleJudge(
        "http://localhost:9/v1", model="m", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=reply))
    )
    assert "Model unavailable" in (await judge.judge(CLAIM, PASSAGES)).reason


async def test_llm_judge_skips_the_call_without_evidence():
    calls = []
    judge = OpenAICompatibleJudge(
        "http://localhost:9/v1",
        model="m",
        transport=httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(500)),
    )
    judgment = await judge.judge(CLAIM, [])
    assert judgment.verdict is Verdict.UNVERIFIABLE
    assert calls == []


async def test_openai_compatible_judge():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        content = '{"verdict": "supported", "evidence_index": 1, "reason": "Matches.", "confidence": 0.7}'
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    judge = OpenAICompatibleJudge(
        "http://localhost:11434/v1/", model="llama3", api_key="test-key", transport=httpx.MockTransport(handler)
    )
    judgment = await judge.judge(CLAIM, PASSAGES)
    assert judgment.verdict is Verdict.SUPPORTED
    assert seen["url"] == "http://localhost:11434/v1/chat/completions"
    assert seen["auth"] == "Bearer test-key"
    assert seen["body"]["response_format"] == {"type": "json_object"}


def test_judge_selection_from_environment():
    assert isinstance(judge_from_env({}), HeuristicJudge)
    env = {"RECEIPTS_LLM_BASE_URL": "http://localhost:8000/v1", "RECEIPTS_LLM_MODEL": "m"}
    assert isinstance(judge_from_env(env), OpenAICompatibleJudge)
    assert isinstance(judge_from_env({**env, "RECEIPTS_JUDGE": "heuristic"}), HeuristicJudge)
    assert isinstance(judge_from_env({"RECEIPTS_LLM_BASE_URL": "http://x/v1"}), HeuristicJudge)  # model required
