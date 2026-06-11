"""Tests for the UC-20 dashboard keyword cloud extraction.

``_extract_review_keywords`` only reads ``review.body``, so unsaved
``ReviewRecord`` instances are enough — no database marker needed and
the suite stays fast (first test still pays jieba's one-off prefix-dict
build, ~1s).

Expectation pinning: jieba's bundled dictionary is simplified-leaning,
so some Traditional Chinese words do not segment cleanly (e.g. 收穫
splits into 收 + 穫). Assertions below only pin words verified to
segment as single tokens with the default dictionary (預習, 上課, 期末,
速度, 學期, 考試), and assert membership rather than the full ordered
list so minor dictionary drift between jieba releases does not break
the suite.
"""
from apps.reviews.models import ReviewRecord
from apps.teacher.views import _extract_review_keywords


def _review(body: str) -> ReviewRecord:
    """Build an unsaved review carrying just the fields the helper reads."""
    return ReviewRecord(body=body, semester="113-2", rating=4)


def test_keywords_are_real_words_not_fixed_window_fragments() -> None:
    # These bodies are the production cases the old regex chopper
    # mangled: [一-鿿]{2,4} findall turned 做一個完整系統 into
    # 做一個完 + 整系統, and 上課都需要自己跟著練習 into 要自己跟.
    reviews = [
        _review("期末要做一個完整系統，收穫很大"),
        _review("上課速度快，需要自己預習"),
        _review("上課都需要自己跟著練習，需要自己預習"),
    ]

    result = _extract_review_keywords(reviews)
    texts = [item["text"] for item in result]

    # Real words jieba segments cleanly must surface.
    assert "預習" in texts
    assert "上課" in texts
    assert "期末" in texts
    # 速度快 vs 速度+快 is a near-tie in jieba's DAG route, and any
    # process-level jieba.add_word call (domain.search primes ~40 custom
    # NL-search terms in the same process) shifts the total frequency
    # enough to flip it. Both segmentations are real words, so accept
    # either — pinning one made this test order-dependent in the full
    # suite.
    assert "速度" in texts or "速度快" in texts

    # The old fixed-window garbage must be gone.
    assert "做一個完" not in texts
    assert "要自己跟" not in texts
    assert "整系統" not in texts


def test_stopwords_are_filtered() -> None:
    reviews = [
        _review("因為老師人很好，所以一個學期下來我們都覺得可以"),
    ]

    result = _extract_review_keywords(reviews)
    texts = [item["text"] for item in result]

    # Informative word survives...
    assert "學期" in texts
    # ...while function words and generic nouns are dropped.
    for stopword in ("因為", "所以", "一個", "我們", "覺得", "可以", "老師"):
        assert stopword not in texts


def test_count_ordering_and_top_k() -> None:
    # Space-separated words segment trivially, so counts are exact:
    # 預習 x3, 考試 x2, 作業 x1.
    reviews = [
        _review("預習 考試 作業"),
        _review("預習 考試"),
        _review("預習"),
    ]

    result = _extract_review_keywords(reviews)

    assert result[0] == {"text": "預習", "count": 3}
    assert result[1] == {"text": "考試", "count": 2}
    assert result[2] == {"text": "作業", "count": 1}

    # top_k truncates after ordering.
    top_two = _extract_review_keywords(reviews, top_k=2)
    assert [item["text"] for item in top_two] == ["預習", "考試"]


def test_empty_and_blank_bodies_yield_no_keywords() -> None:
    reviews = [_review(""), _review("   ")]

    assert _extract_review_keywords(reviews) == []
