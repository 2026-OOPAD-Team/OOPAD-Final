"""LLM result reranker for NL course search.

Same dependency-injection pattern as :mod:`llm_parser`: the domain
class never imports the Anthropic SDK — the apps layer hands in a
``Callable[[str], str]`` that forwards the prompt to Claude with the
reranker system prompt and returns the raw text.

The reranker receives the user's query plus a numbered candidate list
and returns the candidate indices ordered by relevance. Any candidate
the model omits keeps its original relative order after the ranked
ones, so a partial answer can never drop courses from the page.
"""
from __future__ import annotations

import json
from collections.abc import Callable

RERANK_SYSTEM_PROMPT: str = "\n".join((
    "You rank course-search results by relevance to a student's query.",
    "Input: the query, then a numbered list of candidate courses.",
    "Output: STRICT JSON — an array of candidate numbers (integers),",
    "most relevant first. Include only genuinely relevant candidates;",
    "omit irrelevant ones. No prose. No markdown fences.",
    'Example output: [3, 1, 7]',
))


class RerankError(RuntimeError):
    """Raised when the LLM response cannot be parsed into an order."""


class LLMReranker:
    """Order search candidates by LLM-judged relevance.

    Args:
        rerank_call: ``Callable[[str], str]`` that sends the prompt to
            the model (with :data:`RERANK_SYSTEM_PROMPT` as the system
            prompt) and returns the raw response text.
    """

    SYSTEM_PROMPT = RERANK_SYSTEM_PROMPT

    def __init__(self, rerank_call: Callable[[str], str]):
        self._call = rerank_call

    def rerank(self, query: str, candidates: list[str]) -> list[int]:
        """Return candidate indices (0-based) ordered by relevance.

        ``candidates`` are display strings ("課號 課名 · 教師 · 系所").
        Indices the model omits are appended in their original order,
        so the result is always a permutation of ``range(len(...))``.

        Raises :class:`RerankError` on an empty or unparsable response;
        the caller treats that as "keep the existing order".
        """
        if not candidates:
            return []
        lines = [f"Query: {query}", "", "Candidates:"]
        lines.extend(
            f"{i + 1}. {text}" for i, text in enumerate(candidates)
        )
        raw = self._call("\n".join(lines))
        if not raw:
            raise RerankError("empty rerank response")
        text = raw.strip()
        if text.startswith("```"):
            first_newline = text.find("\n")
            if first_newline != -1:
                text = text[first_newline + 1:]
            if text.endswith("```"):
                text = text[:-3]
            text = text.strip()
        try:
            numbers = json.loads(text)
        except json.JSONDecodeError as exc:
            raise RerankError(f"invalid JSON from reranker: {exc}") from exc
        if not isinstance(numbers, list):
            raise RerankError("reranker output is not a list")

        ordered: list[int] = []
        for item in numbers:
            try:
                idx = int(item) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= idx < len(candidates) and idx not in ordered:
                ordered.append(idx)
        ordered.extend(
            i for i in range(len(candidates)) if i not in ordered
        )
        return ordered
