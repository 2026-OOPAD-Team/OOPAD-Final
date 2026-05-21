"""Rule-based NL parser for UC-2 Chinese course-search queries.

This module is intentionally Django-free — it lives in the domain layer
and only relies on ``jieba`` (a pure-Python segmenter). The Anthropic
SDK lives in the apps layer; see ``domain.search.llm_parser`` for the
LLM-side counterpart, which receives the HTTP call as an injected
callable so this layer never imports ``anthropic`` directly.

The parser produces a :class:`ParsedQuery` dataclass that downstream
filter strategies consume via ``SearchContext.extras``. Coverage
target: ~80% of realistic Chinese student queries handled here, with
the LLM fallback wired up in :class:`NLQueryDispatcher` for the long
tail.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

# Keyword tables -----------------------------------------------------------
#
# These tables are class-level constants so the dispatcher / tests can
# introspect them without instantiating a parser. ``RuleBasedNLParser``
# reads from these via ``cls.`` references.

_DAY_MAP: dict[str, int] = {
    # Mandarin day names — covers 週X / 禮拜X / 星期X / 周X variants.
    "週一": 1, "禮拜一": 1, "星期一": 1, "周一": 1,
    "週二": 2, "禮拜二": 2, "星期二": 2, "周二": 2,
    "週三": 3, "禮拜三": 3, "星期三": 3, "周三": 3,
    "週四": 4, "禮拜四": 4, "星期四": 4, "周四": 4,
    "週五": 5, "禮拜五": 5, "星期五": 5, "周五": 5,
    "週六": 6, "禮拜六": 6, "星期六": 6, "周六": 6,
    "週日": 7, "禮拜日": 7, "星期日": 7, "周日": 7,
    "週天": 7, "禮拜天": 7, "星期天": 7, "周天": 7,
}

_PERIOD_BUCKET: dict[str, tuple[int, int]] = {
    # NTNU period numbering: 1-4 morning, 5 noon (alt 5-9 afternoon),
    # 10-15 evening (A..E). The dispatcher picks the most specific
    # match per query so "下午" (afternoon) takes precedence over
    # "中午" (noon) when both could be in scope.
    "早上": (1, 4),
    "上午": (1, 4),
    "中午": (5, 5),
    "下午": (5, 9),
    "午後": (5, 9),
    "傍晚": (10, 11),
    "晚上": (10, 15),
    "夜間": (11, 15),
    "夜晚": (11, 15),
}

_GRADING_KEYWORDS: dict[str, float] = {
    # Positive grading hints — student wants sweet / easy grader.
    "甜": 4.0,
    "甜一點": 3.0,
    "甜一些": 3.0,
    "好過": 3.0,
    "好拿": 3.0,
    "高分": 4.0,
    "佛系": 4.0,
    "佛心": 4.0,
}

_DEPT_ALIASES: dict[str, tuple[str, ...]] = {
    # Common student shorthand → canonical department strings as they
    # appear in the NTNU CourseOffering.department field. The values are
    # tuples of acceptable canonical strings; the parser picks the first
    # element that the live dept_resolver actually returns.
    "資工系": ("CSIE",),
    "資工": ("CSIE",),
    "電機系": ("EE",),
    "電機": ("EE",),
    "數學系": ("MATH", "數學系"),
    "數學": ("MATH", "數學系"),
    "物理系": ("PHYS", "物理系"),
    "化學系": ("CHEM", "化學系"),
    "生科系": ("生科系", "LIFE"),
    "生科": ("生科系", "LIFE"),
    "通識": ("通識",),
    "共同科": ("共同科",),
}

_OR_TOKENS: frozenset[str] = frozenset({"或", "、", "或是", "跟", "和"})
_AND_TOKENS: frozenset[str] = frozenset({"並", "且", "並且", "而且"})

_CREDITS_RE = re.compile(r"(\d+)\s*學分")
_NO_CONFLICT_TOKENS: frozenset[str] = frozenset({"不衝堂", "無衝堂", "不衝突", "不要衝堂"})


@dataclass(frozen=True)
class ParsedQuery:
    """Structured filter parameters extracted from a NL query.

    Every field is optional; a query that mentions only morning classes
    produces ``ParsedQuery(period_range=(1, 4))`` with all other fields
    empty / None. Downstream strategies skip themselves when their
    field is empty.
    """

    days: tuple[int, ...] = ()
    period_range: tuple[int, int] | None = None
    departments: tuple[str, ...] = ()
    department_logic: Literal["or", "and"] = "or"
    grading_sweetness_min: float | None = None
    credits: int | None = None
    rating_min: float | None = None
    a_plus_min: float | None = None
    no_conflict: bool = False
    max_workload: float | None = None
    keywords: tuple[str, ...] = field(default_factory=tuple)

    def is_empty(self) -> bool:
        """Return True when no structured filter was extracted.

        Used by :class:`NLQueryDispatcher` to decide whether to fall back
        to the LLM parser. Leftover keywords alone don't count as a
        structured signal — the rule-based path captures them only for
        fuzzy match downstream.
        """
        return (
            not self.days
            and self.period_range is None
            and not self.departments
            and self.grading_sweetness_min is None
            and self.credits is None
            and self.rating_min is None
            and self.a_plus_min is None
            and not self.no_conflict
            and self.max_workload is None
        )


class RuleBasedNLParser:
    """Convert a Chinese course-search query into a :class:`ParsedQuery`.

    Args:
        dept_resolver: Optional callable mapping a Chinese department
            alias (e.g. ``"資工"``) to a list of canonical strings as
            they appear in the live ``CourseOffering.department`` column.
            When ``None`` the parser falls back to the static
            :data:`_DEPT_ALIASES` table. Injected from the view layer
            so the rules stay Django-free.
    """

    DAY_MAP = _DAY_MAP
    PERIOD_BUCKET = _PERIOD_BUCKET
    GRADING_KEYWORDS = _GRADING_KEYWORDS
    DEPT_ALIASES = _DEPT_ALIASES

    # Tokens we want jieba to keep whole — built once at class load.
    _CUSTOM_DICT: tuple[str, ...] = tuple(
        sorted(
            set(_DAY_MAP)
            | set(_PERIOD_BUCKET)
            | set(_GRADING_KEYWORDS)
            | set(_DEPT_ALIASES)
            | _OR_TOKENS
            | _AND_TOKENS
            | _NO_CONFLICT_TOKENS,
            key=lambda w: (-len(w), w),
        )
    )
    _jieba_primed = False

    def __init__(
        self,
        dept_resolver: Callable[[str], list[str]] | None = None,
    ):
        self._dept_resolver = dept_resolver

    # -- public API --------------------------------------------------

    def parse(self, query: str) -> ParsedQuery:
        """Parse ``query`` into structured filters.

        Returns a :class:`ParsedQuery` with as many fields populated as
        the rule tables can extract. Unmatched terms go into
        ``keywords`` so downstream fuzzy-match has something to chew on.
        """
        if not query or not query.strip():
            return ParsedQuery()

        normalised = self._normalise(query)
        tokens = self._segment(normalised)

        days = self._extract_days(tokens, normalised)
        period_range = self._extract_period_range(tokens, normalised)
        departments, dept_logic, dept_tokens = self._extract_departments(
            tokens, normalised,
        )
        grading_min = self._extract_grading_sweetness(tokens, normalised)
        credits_val = self._extract_credits(normalised)
        no_conflict = self._extract_no_conflict(normalised)

        # Everything we didn't claim above stays as fuzzy-match keywords.
        # Strip whitespace, punctuation, single chars, and any token we
        # already accounted for.
        consumed = (
            set(_DAY_MAP)
            | set(_PERIOD_BUCKET)
            | set(_GRADING_KEYWORDS)
            | set(_DEPT_ALIASES)
            | set(dept_tokens)
            | _OR_TOKENS
            | _AND_TOKENS
            | _NO_CONFLICT_TOKENS
            | {"學分", "的", "課", "課程", "請", "我", "想", "找"}
        )
        keywords = tuple(
            t for t in tokens
            if (
                t.strip()
                and len(t.strip()) > 1
                and t not in consumed
                and not t.isspace()
                and not _CREDITS_RE.fullmatch(t)
            )
        )

        return ParsedQuery(
            days=days,
            period_range=period_range,
            departments=departments,
            department_logic=dept_logic,
            grading_sweetness_min=grading_min,
            credits=credits_val,
            no_conflict=no_conflict,
            keywords=keywords,
        )

    # -- internals ---------------------------------------------------

    @classmethod
    def _prime_jieba(cls) -> None:
        if cls._jieba_primed:
            return
        try:
            import jieba  # noqa: PLC0415 — lazy import keeps domain light
        except ImportError:
            cls._jieba_primed = True
            return
        for word in cls._CUSTOM_DICT:
            jieba.add_word(word)
        cls._jieba_primed = True

    @classmethod
    def _segment(cls, doc: str) -> list[str]:
        """Tokenise ``doc`` via jieba; fall back to single-char split."""
        cls._prime_jieba()
        try:
            import jieba  # noqa: PLC0415 — lazy import
        except ImportError:
            return list(doc)
        return [t for t in jieba.cut(doc) if t]

    @staticmethod
    def _normalise(query: str) -> str:
        """Replace 全形 punctuation with 半形 and collapse whitespace."""
        full_to_half = str.maketrans({
            "，": ",",
            "、": "、",  # keep as separator marker for OR detection
            "。": ".",
            "！": "!",
            "？": "?",
            "（": "(",
            "）": ")",
            "：": ":",
            "；": ";",
            "「": '"',
            "」": '"',
            "　": " ",
        })
        return query.translate(full_to_half).strip()

    @classmethod
    def _extract_days(
        cls, tokens: list[str], raw: str,
    ) -> tuple[int, ...]:
        """Return the set of day numbers (1=Mon..7=Sun) mentioned."""
        found: list[int] = []
        # Token-level first so we honour explicit boundaries.
        for tok in tokens:
            if tok in cls.DAY_MAP:
                day = cls.DAY_MAP[tok]
                if day not in found:
                    found.append(day)
        if found:
            return tuple(found)
        # Substring fallback for cases where jieba split the day word.
        for key, day in cls.DAY_MAP.items():
            if key in raw and day not in found:
                found.append(day)
        return tuple(found)

    @classmethod
    def _extract_period_range(
        cls, tokens: list[str], raw: str,
    ) -> tuple[int, int] | None:
        """Return the most specific period range mentioned.

        When a query mentions both "下午" and "晚上" we take the union
        ``(min, max)`` so the filter accepts either bucket; this is the
        intuitive "afternoon or evening" interpretation.
        """
        spans: list[tuple[int, int]] = []
        for tok in tokens:
            if tok in cls.PERIOD_BUCKET:
                spans.append(cls.PERIOD_BUCKET[tok])
        if not spans:
            for key, span in cls.PERIOD_BUCKET.items():
                if key in raw:
                    spans.append(span)
        if not spans:
            return None
        lo = min(s[0] for s in spans)
        hi = max(s[1] for s in spans)
        return (lo, hi)

    def _extract_departments(
        self, tokens: list[str], raw: str,
    ) -> tuple[tuple[str, ...], Literal["or", "and"], list[str]]:
        """Return (departments, logic, matched_alias_tokens).

        Logic defaults to "or" — student wants courses in any of the
        listed depts. Switches to "and" only if explicit AND tokens
        (並 / 且 / 並且 / 而且) appear between two dept aliases AND no
        OR tokens appear between them.
        """
        # Walk tokens left-to-right; for each dept alias hit, record
        # the position so we can detect the connector between two depts.
        hits: list[tuple[int, str, list[str]]] = []
        for i, tok in enumerate(tokens):
            if tok in self.DEPT_ALIASES:
                canonical = self._resolve_dept(tok)
                if canonical:
                    hits.append((i, tok, canonical))
        # Fallback substring scan for aliases jieba split.
        if not hits:
            for alias in self.DEPT_ALIASES:
                if alias in raw:
                    canonical = self._resolve_dept(alias)
                    if canonical:
                        hits.append((-1, alias, canonical))
                        break  # single substring hit is enough

        if not hits:
            return ((), "or", [])

        # Decide logic by inspecting the connector tokens between
        # consecutive dept hits. Default "or" — that matches the
        # student's intuitive reading of "資工系或生科系".
        logic: Literal["or", "and"] = "or"
        if len(hits) >= 2:
            for (i, _, _), (j, _, _) in zip(hits, hits[1:], strict=False):
                if i < 0 or j < 0:
                    continue
                between = tokens[i + 1 : j]
                if any(t in _AND_TOKENS for t in between) and not any(
                    t in _OR_TOKENS for t in between
                ):
                    logic = "and"
                    break

        departments: list[str] = []
        matched_tokens: list[str] = []
        for _, alias, canonical in hits:
            matched_tokens.append(alias)
            for cand in canonical:
                if cand not in departments:
                    departments.append(cand)
        return (tuple(departments), logic, matched_tokens)

    def _resolve_dept(self, alias: str) -> list[str]:
        """Map a Chinese alias to canonical DB department strings.

        Prefers the injected resolver (live DB lookup) when available;
        falls back to the static :data:`_DEPT_ALIASES` table otherwise.
        """
        if self._dept_resolver is not None:
            resolved = self._dept_resolver(alias) or []
            if resolved:
                return list(resolved)
        return list(self.DEPT_ALIASES.get(alias, ()))

    @classmethod
    def _extract_grading_sweetness(
        cls, tokens: list[str], raw: str,
    ) -> float | None:
        """Pick the highest sweetness threshold any positive keyword hit."""
        # Token-first so a literal "甜一點" beats a substring "甜" match.
        candidates: list[float] = []
        for tok in tokens:
            if tok in cls.GRADING_KEYWORDS:
                candidates.append(cls.GRADING_KEYWORDS[tok])
        if not candidates:
            # Substring fallback. Walk longer keys first so "甜一點"
            # claims the tokens before the bare "甜" can.
            for key in sorted(cls.GRADING_KEYWORDS, key=len, reverse=True):
                if key in raw:
                    candidates.append(cls.GRADING_KEYWORDS[key])
                    break
        if not candidates:
            return None
        # Lower threshold = "asking for somewhat sweet"; higher = "asking
        # for very sweet". We want the strictest threshold that satisfies
        # the loosest hint, which is the *minimum* in the candidate list.
        return min(candidates)

    @staticmethod
    def _extract_credits(raw: str) -> int | None:
        """Pull the leading integer out of any `N 學分` mention."""
        match = _CREDITS_RE.search(raw)
        if not match:
            return None
        try:
            return int(match.group(1))
        except ValueError:
            return None

    @staticmethod
    def _extract_no_conflict(raw: str) -> bool:
        return any(token in raw for token in _NO_CONFLICT_TOKENS)
