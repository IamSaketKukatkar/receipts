"""Pluggable verifiers. Every judge exposes ``name`` and ``async judge(claim, passages)``."""

from typing import Protocol

from ..models import Claim, Judgment, Passage
from .heuristic import HeuristicJudge
from .llm import OpenAICompatibleJudge, judge_from_env


class Judge(Protocol):
    name: str

    async def judge(self, claim: Claim, passages: list[Passage]) -> Judgment: ...


__all__ = ["HeuristicJudge", "Judge", "OpenAICompatibleJudge", "judge_from_env"]
