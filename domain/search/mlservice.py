"""MLService — Adapter wrapping jieba + KeyBERT for UC-2 NL search.

Owner: 呂益鈞

Heavy ML dependencies (``jieba``, ``keybert``) are intentionally imported
lazily inside the method bodies so that ``import domain.search.*`` stays
cheap. The rest of the search domain (Strategy classes, SearchContext)
can be loaded without paying the ~500 MB KeyBERT model download cost.
"""
from __future__ import annotations


class MLService:
    """Extract structured filter params from a Chinese natural-language query."""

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
