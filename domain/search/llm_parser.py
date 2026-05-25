"""LLM-driven NL parser using Anthropic Claude Haiku.

This module stays in the domain layer and therefore must NOT import
``anthropic`` directly (the :file:`.importlinter` ``no-django-in-domain``
contract is paired with a broader rule that keeps domain free of all
external SDKs that the apps layer also owns). The actual SDK call lives
in :mod:`apps.courses.views` and is passed in as a callable:

    parser = AnthropicLLMParser(anthropic_call=lambda prompt: ...)
    parser.parse("禮拜五早上甜一點資工系或生科系")

The callable receives the user's raw query as its only argument and is
expected to return the raw response text from the LLM (the SDK's
``messages.create`` content[0].text).
"""
from __future__ import annotations

import json
from collections.abc import Callable

from domain.search.nl_parser import ParsedQuery

# System prompt — copy-paste into the SDK call site. We keep the canonical
# text here so the LLM contract lives next to the dataclass it must produce.
# The prompt deliberately uses long lines so the LLM sees the schema and
# examples as cohesive units; per-line noqa suppresses ruff's E501 only
# for the long-line strings here.
_PROMPT_LINES: tuple[str, ...] = (
    "You convert Chinese student course-search queries into JSON filters.",
    "",
    "Output STRICT JSON matching this TypeScript type:",
    "{",
    '  "days": number[],',
    '  "period_range": [number, number] | null,',
    '  "departments": string[],',
    '  "department_logic": "or" | "and",',
    '  "grading_sweetness_min": number | null,',
    '  "credits": number | null,',
    '  "rating_min": number | null,',
    '  "a_plus_min": number | null,',
    '  "no_conflict": boolean,',
    '  "max_workload": number | null,',
    '  "keywords": string[]',
    "}",
    "",
    "Field semantics:",
    "- days: weekday integers 1..7 (1=Monday, 7=Sunday). Empty array if not mentioned.",  # noqa: E501
    "- period_range: [lo, hi] inclusive in NTNU 1..15 period numbering"
    " (1-4 morning, 5 noon, 5-9 afternoon, 10-15 evening). null if no time-of-day mentioned.",  # noqa: E501
    "- departments: canonical NTNU department strings as they appear in the course"
    ' catalog (e.g. "CSIE", "EE", "MATH", "生科系", "通識"). Empty array if no'
    " department mentioned.",
    "- department_logic: \"or\" when student wants any of the listed depts;"
    " \"and\" only when they explicitly want courses in all listed depts.",
    "- grading_sweetness_min: 0..5 minimum required A+ rate threshold proxy."
    " Use 3.0 for \"甜一點/好過\", 4.0 for \"甜/高分/佛系\", null if not mentioned.",
    "- credits: integer credit count if explicitly requested (e.g. \"3 學分\")."
    " null otherwise.",
    "- rating_min: 0..5 minimum average rating if mentioned (e.g. \"高評價\")."
    " null otherwise.",
    "- a_plus_min: 0..100 minimum A+ percentage if mentioned (e.g. \"A+ 率高\")."
    " null otherwise.",
    "- no_conflict: true when the student says \"不衝堂\" or equivalent.",
    "- max_workload: 0..5 maximum workload if mentioned. null otherwise.",
    "- keywords: any leftover Chinese terms the schema cannot capture"
    " (course-name hints, teacher names, topic keywords).",
    "",
    "Examples:",
    '"禮拜五早上甜一點資工系或生科系" -> {"days":[5],"period_range":[1,4],"departments":["CSIE","生科系"],"department_logic":"or","grading_sweetness_min":3.0,"credits":null,"rating_min":null,"a_plus_min":null,"no_conflict":false,"max_workload":null,"keywords":[]}',  # noqa: E501
    '"3 學分通識不衝堂" -> {"days":[],"period_range":null,"departments":["通識"],"department_logic":"or","grading_sweetness_min":null,"credits":3,"rating_min":null,"a_plus_min":null,"no_conflict":true,"max_workload":null,"keywords":[]}',  # noqa: E501
    '"林軒田老師的機器學習" -> {"days":[],"period_range":null,"departments":[],"department_logic":"or","grading_sweetness_min":null,"credits":null,"rating_min":null,"a_plus_min":null,"no_conflict":false,"max_workload":null,"keywords":["林軒田","機器學習"]}',  # noqa: E501
    "",
    "No prose. No markdown fences. Just the JSON object.",
)
ANTHROPIC_SYSTEM_PROMPT: str = "\n".join(_PROMPT_LINES)


class LLMParseError(RuntimeError):
    """Raised when the LLM response cannot be parsed into ParsedQuery.

    The dispatcher catches this and falls back to the rule-based result.
    """


class AnthropicLLMParser:
    """Long-tail NL parser. Delegates the actual API call to an injected callable.

    Args:
        anthropic_call: ``Callable[[str], str]`` that takes the user
            query and returns the LLM's raw text response. The apps
            layer wraps the Anthropic SDK and passes the bound method;
            tests pass a static stub.
    """

    SYSTEM_PROMPT = ANTHROPIC_SYSTEM_PROMPT

    def __init__(self, anthropic_call: Callable[[str], str]):
        self._call = anthropic_call

    def parse(self, query: str) -> ParsedQuery:
        """Run the query through the LLM and decode its JSON response.

        Raises :class:`LLMParseError` when the response is missing,
        not valid JSON, or fails the schema check. The dispatcher
        treats any exception as "fall back to the rule result".
        """
        if not query or not query.strip():
            return ParsedQuery()
        raw = self._call(query)
        if not raw:
            raise LLMParseError("empty LLM response")
        try:
            payload = _strip_and_load_json(raw)
        except json.JSONDecodeError as exc:
            raise LLMParseError(f"invalid JSON from LLM: {exc}") from exc
        return _coerce_payload(payload)


def _strip_and_load_json(raw: str) -> dict:
    """Return the parsed JSON object from a raw LLM response.

    LLMs sometimes wrap their output in ```json ... ``` fences despite
    the system prompt asking otherwise. We strip those defensively, then
    parse. Anything that still doesn't decode raises straight up.
    """
    text = raw.strip()
    if text.startswith("```"):
        # Drop the opening fence (possibly ```json) and the trailing fence.
        first_newline = text.find("\n")
        if first_newline != -1:
            text = text[first_newline + 1 :]
        if text.endswith("```"):
            text = text[: -3]
        text = text.strip()
    obj = json.loads(text)
    if not isinstance(obj, dict):
        raise json.JSONDecodeError("expected object", text, 0)
    return obj


def _coerce_payload(payload: dict) -> ParsedQuery:
    """Translate the LLM's JSON dict into a :class:`ParsedQuery`.

    Silently coerces types we trust and drops invalid entries (e.g.
    days outside 1..7). On any field that can't be coerced we leave
    the dataclass default in place — never raise.
    """
    days = _safe_int_tuple(payload.get("days"), valid=range(1, 8))
    period_range = _safe_period_range(payload.get("period_range"))
    departments = _safe_str_tuple(payload.get("departments"))
    logic_raw = payload.get("department_logic") or "or"
    department_logic = "and" if str(logic_raw).lower() == "and" else "or"
    free_days = _safe_int_tuple(payload.get("free_days"), valid=range(1, 8))
    period_start = _safe_int_scalar(payload.get("period_start"))
    if period_start is not None and (period_start < 1 or period_start > 15):
        period_start = None
    instructor_raw = payload.get("instructor")
    instructor: str | None = None
    if isinstance(instructor_raw, str) and instructor_raw.strip():
        instructor = instructor_raw.strip()
    subject_keywords = _safe_str_tuple(payload.get("subject_keywords"))

    return ParsedQuery(
        days=days,
        period_range=period_range,
        departments=departments,
        department_logic=department_logic,
        grading_sweetness_min=_safe_float(payload.get("grading_sweetness_min")),
        credits=_safe_int_scalar(payload.get("credits")),
        rating_min=_safe_float(payload.get("rating_min")),
        a_plus_min=_safe_float(payload.get("a_plus_min")),
        no_conflict=bool(payload.get("no_conflict", False)),
        max_workload=_safe_float(payload.get("max_workload")),
        keywords=_safe_str_tuple(payload.get("keywords")),
        free_days=free_days,
        period_start=period_start,
        instructor=instructor,
        subject_keywords=subject_keywords,
    )


def _safe_int_tuple(value, *, valid) -> tuple[int, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    out: list[int] = []
    for item in value:
        try:
            i = int(item)
        except (TypeError, ValueError):
            continue
        if i in valid and i not in out:
            out.append(i)
    return tuple(out)


def _safe_period_range(value) -> tuple[int, int] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    try:
        lo, hi = int(value[0]), int(value[1])
    except (TypeError, ValueError):
        return None
    if lo < 1 or hi > 15 or lo > hi:
        return None
    return (lo, hi)


def _safe_str_tuple(value) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    out: list[str] = []
    for item in value:
        if isinstance(item, str) and item.strip():
            cleaned = item.strip()
            if cleaned not in out:
                out.append(cleaned)
    return tuple(out)


def _safe_float(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _safe_int_scalar(value) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
