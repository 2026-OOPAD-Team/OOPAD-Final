"""Unit tests for MLService — UC-2 NL extraction.

KeyBERT is mocked out so these tests stay fast and don't require the
~500 MB sentence-transformer model. They focus on the deterministic parts
of the pipeline: jieba dictionary priming, MAPPING_RULES synonym lookup,
and the day / periods substring fallback.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def _reset_mlservice_state():
    """Reset class-level caches between tests so order is irrelevant."""
    from domain.search.mlservice import MLService

    saved_model = MLService._model
    saved_jieba_ready = MLService._jieba_ready
    MLService._model = None
    MLService._jieba_ready = False
    yield
    MLService._model = saved_model
    MLService._jieba_ready = saved_jieba_ready


class _FakeKeyBERT:
    """Stand-in for KeyBERT model. Returns scripted keywords by query."""

    def __init__(self, scripted: dict[str, list[tuple[str, float]]] | None = None):
        self.scripted = scripted or {}
        self.calls: list[str] = []

    def extract_keywords(self, doc: str, top_n: int = 10):
        self.calls.append(doc)
        return self.scripted.get(doc, [])


def _patch_model(model):
    from domain.search.mlservice import MLService
    return patch.object(MLService, "get_model", return_value=model)


# ---------------------------------------------------------------------------
# MAPPING_RULES synonym matching
# ---------------------------------------------------------------------------


def test_extract_picks_up_credits_three() -> None:
    from domain.search.mlservice import MLService

    fake = _FakeKeyBERT(scripted={"3學分 的 課": [("3學分", 0.9)]})
    with _patch_model(fake):
        result = MLService.extract_params("3學分的課")
    assert result.get("credits") == 3


def test_extract_picks_up_category_required_and_department_cs() -> None:
    from domain.search.mlservice import MLService

    fake = _FakeKeyBERT(scripted={
        "資工系 必修": [("資工系", 0.85), ("必修", 0.7)],
    })
    # _segment is patched too so the scripted KeyBERT doc key matches what
    # extract_params actually feeds in.
    with _patch_model(fake), patch.object(
        MLService, "_segment", return_value=["資工系", "必修"],
    ):
        result = MLService.extract_params("資工系必修")
    assert result.get("category") == "required"
    assert result.get("department") == "cs"


def test_low_score_keywords_are_ignored() -> None:
    from domain.search.mlservice import MLService

    fake = _FakeKeyBERT(scripted={
        # Score below 0.3 threshold → ignored even though it matches a rule.
        "高評價": [("高評價", 0.1)],
    })
    with _patch_model(fake), patch.object(
        MLService, "_segment", return_value=["高評價"],
    ):
        result = MLService.extract_params("高評價")
    assert "min_rating" not in result


# ---------------------------------------------------------------------------
# Substring fallback for day / periods
# ---------------------------------------------------------------------------


def test_day_fallback_when_keybert_returns_empty() -> None:
    """週X tokens score low in KeyBERT → substring scan must catch them."""
    from domain.search.mlservice import MLService

    fake = _FakeKeyBERT()  # No scripted output — empty keyword list.
    with _patch_model(fake), patch.object(
        MLService, "_segment", return_value=["週", "一", "的", "課"],
    ):
        result = MLService.extract_params("週一的課")
    assert result.get("day") == 1


def test_periods_fallback_afternoon() -> None:
    from domain.search.mlservice import MLService

    fake = _FakeKeyBERT()
    with _patch_model(fake), patch.object(
        MLService, "_segment", return_value=["下午", "的", "課"],
    ):
        result = MLService.extract_params("下午的課")
    assert result.get("periods") == (5, 6, 7, 8)


def test_combined_day_and_periods_substring() -> None:
    """『週五下午』 should resolve to both day=5 and periods=(5..8)."""
    from domain.search.mlservice import MLService

    fake = _FakeKeyBERT()
    with _patch_model(fake), patch.object(
        MLService, "_segment", return_value=["週五", "下午"],
    ):
        result = MLService.extract_params("週五下午")
    assert result.get("day") == 5
    assert result.get("periods") == (5, 6, 7, 8)


# ---------------------------------------------------------------------------
# Side-effect guards
# ---------------------------------------------------------------------------


def test_prime_jieba_runs_only_once() -> None:
    from domain.search import mlservice as mlservice_mod

    with patch.object(mlservice_mod, "jieba", create=True) as fake_jieba:
        # We need a real jieba reference for the lazy import to find — but
        # the lazy import is `import jieba` inside the function, so we patch
        # via sys.modules instead.
        import sys

        # IMPORTANT: snapshot the real jieba module before we shadow it so
        # we can restore it afterwards. If we just ``pop`` we tear down the
        # real module's custom-dictionary state, which makes every later
        # test that depends on ``jieba.add_word`` segmentation flake.
        real_jieba = sys.modules.get("jieba")
        sys.modules["jieba"] = fake_jieba
        try:
            mlservice_mod.MLService._jieba_ready = False
            mlservice_mod.MLService._prime_jieba()
            mlservice_mod.MLService._prime_jieba()
            mlservice_mod.MLService._prime_jieba()
            # add_word should be called len(CUSTOM_WORDS) times — once per
            # word, not multiplied by the three _prime_jieba calls.
            assert fake_jieba.add_word.call_count == len(
                mlservice_mod.MLService.CUSTOM_WORDS,
            )
        finally:
            if real_jieba is not None:
                sys.modules["jieba"] = real_jieba
            else:
                sys.modules.pop("jieba", None)


def test_no_match_returns_empty_dict() -> None:
    from domain.search.mlservice import MLService

    fake = _FakeKeyBERT()
    with _patch_model(fake), patch.object(
        MLService, "_segment", return_value=["完", "全", "無", "關"],
    ):
        result = MLService.extract_params("完全無關")
    assert result == {}
