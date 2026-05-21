"""NL query parsing for UC-2 — hybrid rule + LLM dispatcher.

Owner: 呂益鈞

This module hosts two things:

1. :class:`NLQueryDispatcher` — the modern entry point. Routes a query
   through the configured parser path (rules / llm / hybrid / none).
   The dispatcher is Django-free; the view layer injects an
   ``anthropic_call`` callable into the LLM parser so the SDK import
   never reaches this layer.

2. :class:`MLService` — legacy KeyBERT-backed extractor kept for
   backward compatibility with existing tests / older callers.
   Heavy ML dependencies (``jieba``, ``keybert``) are imported lazily
   inside the method bodies so ``import domain.search.*`` stays cheap.

New code should use :class:`NLQueryDispatcher`. The view in
``apps.courses.views`` wires up provider selection via the
``DJANGO_NL_PROVIDER`` env var.
"""
from __future__ import annotations

from typing import Literal

from domain.search.llm_parser import AnthropicLLMParser
from domain.search.nl_parser import ParsedQuery, RuleBasedNLParser

Provider = Literal["rules", "llm", "hybrid", "none"]


class NLQueryDispatcher:
    """Dispatch a query through the configured parser path.

    The dispatcher itself is pure — it doesn't read env vars or import
    Django. The view layer reads ``DJANGO_NL_PROVIDER`` and passes the
    string in. This keeps the env-var contract single-source-of-truth
    on the apps layer and lets tests exercise every branch deterministically.

    Args:
        provider: One of ``"rules"`` / ``"llm"`` / ``"hybrid"`` / ``"none"``.
            See module docstring for semantics. Defaults to ``"hybrid"``.
        rule_parser: Required for every provider except ``"llm"``-only
            (where it's still used as the safety-net fallback on API
            failure). Defaults to a fresh :class:`RuleBasedNLParser`
            with no DB-backed resolver — fine for unit tests.
        llm_parser: Required when provider is ``"llm"`` or ``"hybrid"``.
            When ``None`` and provider needs it, the dispatcher
            silently degrades to rule-based to keep the endpoint live
            in envs where the API key isn't configured.
    """

    def __init__(
        self,
        provider: Provider = "hybrid",
        rule_parser: RuleBasedNLParser | None = None,
        llm_parser: AnthropicLLMParser | None = None,
    ):
        self.provider: Provider = provider
        self.rule_parser = rule_parser or RuleBasedNLParser()
        self.llm_parser = llm_parser

    # -- public API --------------------------------------------------

    def parse(self, query: str) -> ParsedQuery:
        """Run ``query`` through the configured path.

        On any failure of the heavier path (LLM API down, missing
        SDK, malformed response) the dispatcher quietly falls back to
        the rule-based result so the live endpoint never returns 500.
        """
        if self.provider == "rules":
            return self.rule_parser.parse(query)

        if self.provider == "llm":
            if self.llm_parser is None:
                return self.rule_parser.parse(query)
            try:
                return self.llm_parser.parse(query)
            except Exception:  # noqa: BLE001 — fail-open on any LLM glitch
                return self.rule_parser.parse(query)

        if self.provider == "hybrid":
            rule_result = self.rule_parser.parse(query)
            if self._is_high_confidence(rule_result):
                return rule_result
            if self.llm_parser is None:
                return rule_result
            try:
                return self.llm_parser.parse(query)
            except Exception:  # noqa: BLE001 — fail-open on any LLM glitch
                return rule_result

        # provider == "none" (or any unknown value) — keep PR #60
        # jieba-only safety net by returning the rule result, which
        # already supplies keywords for downstream fuzzy match.
        return self.rule_parser.parse(query)

    # -- internals ---------------------------------------------------

    @staticmethod
    def _is_high_confidence(parsed: ParsedQuery) -> bool:
        """Return True when the rule pass extracted at least one structured filter.

        Leftover keywords alone don't count — those just feed fuzzy
        match downstream and are exactly the case where the LLM
        fallback is most useful.
        """
        return not parsed.is_empty()


# ----------------------------------------------------------------------
# Legacy MLService — kept so the existing tests keep passing.
# ----------------------------------------------------------------------

class MLService:
    """Extract structured filter params from a Chinese NL query (legacy).

    Pre-existing KeyBERT-backed pipeline. New callers should use
    :class:`NLQueryDispatcher` instead; this class stays so the
    KeyBERT path is still available behind the
    ``DJANGO_ENABLE_ML_SEARCH`` env-var gate and the existing unit
    tests don't regress.
    """

    _model = None  # KeyBERT model cache (lazy-initialised on first use).
    _jieba_ready = False  # True once CUSTOM_WORDS have been registered.

    # Words below are added to jieba's dictionary so segmentation does not
    # split common course-search terms (e.g. "資工系" must stay whole).
    CUSTOM_WORDS = (
        "資工系", "數學系", "3學分", "三學分", "2學分", "兩學分", "二學分",
        "必修", "選修", "通識", "第一節", "週一", "週二", "週三",
        "週四", "週五", "週六", "週日", "上午", "下午", "晚上", "高評價",
    )

    # field name → {target value: list of trigger synonyms}.
    MAPPING_RULES: dict[str, dict] = {
        "credits": {3: ["3學分", "三學分"], 2: ["2學分", "兩學分", "二學分"], 1: ["1學分"]},
        "day": {1: ["週一", "星期一"], 2: ["週二"], 3: ["週三"], 4: ["週四"], 5: ["週五"]},
        "department": {"cs": ["資工系", "資工"], "math": ["數學系"]},
        "category": {"required": ["必修"], "elective": ["選修"], "general": ["通識"]},
        "min_rating": {4.0: ["評價4", "高評價", "好評"]},
        "periods": {
            (1, 2, 3, 4): ["上午", "早上", "早課"],
            (5, 6, 7, 8): ["下午", "午後"],
            (9, 10): ["晚上", "夜間"],
        },
    }

    @classmethod
    def get_model(cls):
        """Return the cached KeyBERT model, loading lazily on first call."""
        if cls._model is None:
            from keybert import KeyBERT  # noqa: PLC0415 — lazy import
            cls._model = KeyBERT(model="paraphrase-multilingual-MiniLM-L12-v2")
        return cls._model

    @classmethod
    def _prime_jieba(cls) -> None:
        """Register CUSTOM_WORDS with jieba once per process."""
        if cls._jieba_ready:
            return
        import jieba  # noqa: PLC0415 — lazy import
        for word in cls.CUSTOM_WORDS:
            jieba.add_word(word)
        cls._jieba_ready = True

    @classmethod
    def _segment(cls, doc: str) -> list[str]:
        import jieba  # noqa: PLC0415 — lazy import
        return list(jieba.cut(doc))

    @classmethod
    def _apply_rules(cls, parsed: dict, kw: str) -> None:
        """Update ``parsed`` in place with any rule a keyword matches."""
        for field, rule_map in cls.MAPPING_RULES.items():
            for target_val, synonyms in rule_map.items():
                if any(syn in kw for syn in synonyms):
                    parsed[field] = target_val

    @classmethod
    def extract_params(cls, doc: str) -> dict:
        """Return the structured filter params extracted from ``doc``.

        Pipeline:
          1. KeyBERT semantic keyword extraction (top 10, score >= 0.3).
          2. MAPPING_RULES synonym match on each keyword.
          3. Direct substring scan over the raw doc for day / periods —
             these words score low in KeyBERT so the substring pass is the
             reliable fallback.
        """
        cls._prime_jieba()
        kw_model = cls.get_model()
        segmented_doc = " ".join(cls._segment(doc))

        keywords = kw_model.extract_keywords(segmented_doc, top_n=10)

        parsed: dict = {}
        for kw, score in keywords:
            if score < 0.3:
                continue
            cls._apply_rules(parsed, kw)

        # Fallback: KeyBERT often misses short day / period words, so scan the
        # raw doc directly.
        for field in ("day", "periods"):
            if field in parsed:
                continue
            for target_val, synonyms in cls.MAPPING_RULES[field].items():
                if any(syn in doc for syn in synonyms):
                    parsed[field] = target_val
                    break

        return parsed
