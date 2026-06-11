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

# "週X沒課" / "不要週X" / "避開週三" / "免週三" — student wants that
# weekday to be free. We treat these as negative (free-day) hints
# rather than positive day filters; FreeDayFilter excludes any course
# that has a class on the flagged day.
_FREE_DAY_NEG_TOKENS: tuple[str, ...] = (
    "沒課", "無課", "沒事", "有空", "空堂", "空檔",
    "不要", "避開", "避免", "別", "不想", "免",
)

# Chinese ordinal characters for period numbers. NTNU uses 1..10 then
# A..E; the rule parser sees Chinese ordinals (一..十) and emits the
# matching period integer. Periods A..E are 11..15.
_CHINESE_ORDINAL: dict[str, int] = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
    "1": 1, "2": 2, "3": 3, "4": 4, "5": 5,
    "6": 6, "7": 7, "8": 8, "9": 9,
    "A": 11, "B": 12, "C": 13, "D": 14, "E": 15,
    "a": 11, "b": 12, "c": 13, "d": 14, "e": 15,
}
# "第一節" / "第3節" / "第A節" etc. — pick the first such mention.
_PERIOD_START_RE = re.compile(
    r"第\s*([一二三四五六七八九十1-9A-Ea-e])\s*節"
)
# Compound "週X第Y節" — when both day and period number appear we keep
# both signals (DayFilter + PeriodStartFilter).
# Standalone numeric periods like "週一1節" or "週一上1節" stay out
# of scope to avoid false positives on "1 學分" type phrases.

# Rating threshold phrases. Captures "評價4以上 / 評分高於 4 / 評分超過 3.5 / 評分 >= 4".
_RATING_MIN_RE = re.compile(
    r"(?:評價|評分|分數)\s*(?:高於|超過|大於|>=|≥|>)?\s*"
    r"(\d+(?:\.\d+)?)\s*(?:分)?\s*(?:以上|或以上)?"
)

# Common course-name shorthands used by NTNU students. The values are
# substrings that match course names in the catalog ("線性代數" appears
# in the official catalog as "線性代數一/二", so a substring filter is
# enough). Maintained by hand — extend as new abbreviations appear.
_SUBJECT_ALIASES: dict[str, tuple[str, ...]] = {
    "線代": ("線性代數",),
    "微積": ("微積分",),
    "微積分": ("微積分",),
    "離散": ("離散數學",),
    "機概": ("計算機概論",),
    "計概": ("計算機概論",),
    "資結": ("資料結構",),
    "演算": ("演算法",),
    "ML": ("機器學習",),
    "DL": ("深度學習",),
    "OOP": ("物件導向", "物件導向程式設計"),
    "OS": ("作業系統",),
    "DB": ("資料庫",),
    "計組": ("計算機組織", "計算機結構"),
    "計結": ("計算機結構",),
    "編譯": ("編譯器",),
    "系統": ("作業系統",),
    "普物": ("普通物理",),
    "普化": ("普通化學",),
}

# Instructor hint — "X 老師" or "X 教授" with the name appearing
# immediately before. Accepts a 1..6 Han-character prefix so 1-char
# Chinese family names (陳, 林, 王 ...) still register. Single-char
# matches typically resolve to the surname-only proxy ("陳教授") which
# InstructorFilter then substring-matches against the catalog.
_INSTRUCTOR_RE = re.compile(r"([一-鿿]{1,6})\s*(?:老師|教授)")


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
    # New rule-parser outputs (PR: wire NL predicates into filter).
    free_days: tuple[int, ...] = ()
    period_start: int | None = None
    instructor: str | None = None
    subject_keywords: tuple[str, ...] = field(default_factory=tuple)
    # Course-type bucket ("ge" / "common" / "required" / "elective").
    # The LLM parser maps intent words like 通識 / 共同科 here instead of
    # treating them as department names, so the view can filter on the
    # real category dimension.
    category: str | None = None
    # Synonym expansion groups — one tuple per concept, each holding
    # interchangeable phrasings (資安 → (資安, 資訊安全, 網路安全)).
    # Matching is ALL-groups / ANY-synonym-within-a-group, so 資安
    # reaches courses literally named 資訊安全. ``keywords`` keeps the
    # head term of each group for chips and fallback passes.
    keyword_groups: tuple[tuple[str, ...], ...] = field(default_factory=tuple)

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
            and not self.free_days
            and self.period_start is None
            and self.instructor is None
            and not self.subject_keywords
            and self.category is None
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
    SUBJECT_ALIASES = _SUBJECT_ALIASES

    # Tokens we want jieba to keep whole — built once at class load.
    _CUSTOM_DICT: tuple[str, ...] = tuple(
        sorted(
            set(_DAY_MAP)
            | set(_PERIOD_BUCKET)
            | set(_GRADING_KEYWORDS)
            | set(_DEPT_ALIASES)
            | set(_SUBJECT_ALIASES)
            | _OR_TOKENS
            | _AND_TOKENS
            | _NO_CONFLICT_TOKENS
            | set(_FREE_DAY_NEG_TOKENS),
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

        # Split day mentions into positive ("週三的課") and negative
        # ("週三沒課的線代") buckets. The negative bucket feeds
        # FreeDayFilter; the positive bucket keeps the DayFilter
        # contract.
        days, free_days = self._extract_days(tokens, normalised)
        period_range = self._extract_period_range(tokens, normalised)
        period_start = self._extract_period_start(normalised)
        departments, dept_logic, dept_tokens = self._extract_departments(
            tokens, normalised,
        )
        grading_min = self._extract_grading_sweetness(tokens, normalised)
        credits_val = self._extract_credits(normalised)
        no_conflict = self._extract_no_conflict(normalised)
        rating_min = self._extract_rating_min(normalised)
        instructor, instructor_token = self._extract_instructor(normalised)
        subject_keywords, subject_alias_tokens = self._extract_subject_keywords(
            tokens, normalised,
        )

        # Everything we didn't claim above stays as fuzzy-match keywords.
        # Strip whitespace, punctuation, single chars, and any token we
        # already accounted for.
        consumed = (
            set(_DAY_MAP)
            | set(_PERIOD_BUCKET)
            | set(_GRADING_KEYWORDS)
            | set(_DEPT_ALIASES)
            | set(dept_tokens)
            | set(subject_alias_tokens)
            | set(_FREE_DAY_NEG_TOKENS)
            | _OR_TOKENS
            | _AND_TOKENS
            | _NO_CONFLICT_TOKENS
            | {"學分", "的", "課", "課程", "請", "我", "想", "找", "節", "第"}
        )
        if instructor_token:
            consumed.add(instructor_token)
            consumed.add(f"{instructor_token}老師")
            consumed.add(f"{instructor_token}教授")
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
            rating_min=rating_min,
            no_conflict=no_conflict,
            keywords=keywords,
            free_days=free_days,
            period_start=period_start,
            instructor=instructor,
            subject_keywords=subject_keywords,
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
    ) -> tuple[tuple[int, ...], tuple[int, ...]]:
        """Return ``(positive_days, free_days)`` extracted from the query.

        A day mention paired with a negation token nearby ("週三沒課",
        "不要週三", "避開週三") becomes a *free* day — the student
        wants that weekday to stay empty. All other mentions are
        positive (the student wants courses on that day).

        We scan the raw string for each day key; for every hit we check
        a small character window on either side for a negation marker.
        That window is intentionally narrow (12 chars) so a negation
        elsewhere in the query doesn't flip an unrelated day.
        """
        positive: list[int] = []
        free: list[int] = []
        window = 12
        # Walk the raw string to catch every occurrence even when jieba
        # left the day phrase whole or split it. We look at all the
        # day keys in descending length order so "禮拜五" matches
        # before "禮拜".
        for key in sorted(cls.DAY_MAP, key=len, reverse=True):
            day = cls.DAY_MAP[key]
            search_from = 0
            while True:
                idx = raw.find(key, search_from)
                if idx == -1:
                    break
                search_from = idx + len(key)
                # Inspect the surrounding window for a negation marker.
                start = max(0, idx - window)
                end = min(len(raw), idx + len(key) + window)
                context = raw[start:end]
                if any(neg in context for neg in _FREE_DAY_NEG_TOKENS):
                    if day not in free:
                        free.append(day)
                else:
                    if day not in positive:
                        positive.append(day)
        # If a day is in both buckets (e.g. "週三沒課，週五找一門")
        # the substring scan correctly recorded both; keep them separate.
        return tuple(positive), tuple(free)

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

    @staticmethod
    def _extract_period_start(raw: str) -> int | None:
        """Return the integer period the student named, or None.

        Captures "第一節" / "第3節" / "第A節". Only the first match is
        returned — compound queries like "第一節到第三節" would be
        better handled by the LLM fallback or a future range extractor.
        """
        match = _PERIOD_START_RE.search(raw)
        if not match:
            return None
        token = match.group(1)
        return _CHINESE_ORDINAL.get(token)

    @staticmethod
    def _extract_rating_min(raw: str) -> float | None:
        """Return the minimum rating asked for (e.g. "評價4以上") or None.

        We anchor on the keyword 評價/評分/分數 so a bare "4" or a
        random "4 以上" elsewhere in the query doesn't pick up.
        """
        match = _RATING_MIN_RE.search(raw)
        if not match:
            return None
        try:
            value = float(match.group(1))
        except ValueError:
            return None
        if value < 0 or value > 5:
            return None
        return value

    @staticmethod
    def _extract_instructor(raw: str) -> tuple[str | None, str]:
        """Return (instructor_name, alias_token).

        Matches "X 老師 / X 教授" where X is 2..6 Han characters. The
        alias token is what the consumed-set should ignore in the
        keyword leftovers; if no match, both fields are empty.
        """
        match = _INSTRUCTOR_RE.search(raw)
        if not match:
            return None, ""
        name = match.group(1).strip()
        if not name:
            return None, ""
        return name, name

    @classmethod
    def _extract_subject_keywords(
        cls, tokens: list[str], raw: str,
    ) -> tuple[tuple[str, ...], list[str]]:
        """Return (canonical_subject_substrings, matched_alias_tokens).

        Walks the SUBJECT_ALIASES table; for every alias that appears
        in the query (either as a discrete token or as a substring) we
        emit the canonical substring set. Used by SubjectKeywordFilter
        to narrow the catalog down to courses whose name actually
        contains the looked-for subject (so "線代" doesn't return
        every course on Wednesday with "代" anywhere in its name).
        """
        hits: list[str] = []
        matched_aliases: list[str] = []
        token_set = set(tokens)
        # Longest aliases first so "微積分" claims before bare "微積".
        for alias in sorted(cls.SUBJECT_ALIASES, key=len, reverse=True):
            if alias in token_set or alias in raw:
                matched_aliases.append(alias)
                for canonical in cls.SUBJECT_ALIASES[alias]:
                    if canonical not in hits:
                        hits.append(canonical)
        return tuple(hits), matched_aliases
