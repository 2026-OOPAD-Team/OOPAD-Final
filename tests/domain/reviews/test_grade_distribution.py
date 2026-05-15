"""UC-12: GradeDistribution domain value object tests.

These are pure Python tests — no Django, no DB.
They will FAIL until you create domain/reviews/grade_distribution.py.
"""
import dataclasses

import pytest

from domain.reviews.grade_distribution import GradeDistribution


def _make_dist(**kwargs) -> GradeDistribution:
    defaults = {
        "year": "113-1",
        "a_plus_rate": 0.32,
        "a_rate": 0.28,
        "b_rate": 0.25,
        "c_or_lower_rate": 0.15,
    }
    defaults.update(kwargs)
    return GradeDistribution(**defaults)


# ── basic construction ──────────────────────────────────────────────────────

def test_grade_distribution_stores_year() -> None:
    d = _make_dist(year="112-2")
    assert d.year == "112-2"


def test_grade_distribution_stores_rates() -> None:
    d = _make_dist(a_plus_rate=0.40, a_rate=0.30, b_rate=0.20, c_or_lower_rate=0.10)
    assert d.a_plus_rate == 0.40
    assert d.a_rate == 0.30
    assert d.b_rate == 0.20
    assert d.c_or_lower_rate == 0.10


# ── above_a_rate ────────────────────────────────────────────────────────────

def test_above_a_rate_sums_a_plus_and_a() -> None:
    d = _make_dist(a_plus_rate=0.32, a_rate=0.28)
    assert abs(d.above_a_rate() - 0.60) < 1e-9


def test_above_a_rate_zero_when_both_zero() -> None:
    d = _make_dist(a_plus_rate=0.0, a_rate=0.0, b_rate=0.6, c_or_lower_rate=0.4)
    assert d.above_a_rate() == 0.0


# ── is_grade_friendly ───────────────────────────────────────────────────────

def test_is_grade_friendly_true_when_above_threshold() -> None:
    d = _make_dist(a_plus_rate=0.35, a_rate=0.30)  # above_a = 0.65
    assert d.is_grade_friendly(threshold=0.40) is True


def test_is_grade_friendly_false_when_below_threshold() -> None:
    d = _make_dist(a_plus_rate=0.10, a_rate=0.15)  # above_a = 0.25
    assert d.is_grade_friendly(threshold=0.40) is False


def test_is_grade_friendly_uses_default_threshold() -> None:
    d = _make_dist(a_plus_rate=0.25, a_rate=0.20)  # above_a = 0.45 > 0.40
    assert d.is_grade_friendly() is True


def test_is_grade_friendly_at_threshold_counts_as_friendly() -> None:
    """Boundary case: a course exactly at the threshold meets the bar.

    ``is_grade_friendly`` uses ``>=`` so the threshold is interpreted as
    the minimum acceptable above-A rate. This makes the comparison
    well-defined for cohorts whose stats happen to land exactly on the
    rounded threshold value.
    """
    # 0.40 + 0.00 is exactly representable in float, so no epsilon needed.
    d = _make_dist(a_plus_rate=0.40, a_rate=0.00, b_rate=0.40, c_or_lower_rate=0.20)
    assert d.is_grade_friendly(threshold=0.40) is True


# ── to_chart_dict ────────────────────────────────────────────────────────────

def test_to_chart_dict_returns_four_buckets() -> None:
    d = _make_dist(a_plus_rate=0.32, a_rate=0.28, b_rate=0.25, c_or_lower_rate=0.15)
    result = d.to_chart_dict()
    assert set(result.keys()) == {"A+", "A", "B", "C以下"}


def test_to_chart_dict_converts_to_percentage_integers() -> None:
    d = _make_dist(a_plus_rate=0.32, a_rate=0.28, b_rate=0.25, c_or_lower_rate=0.15)
    result = d.to_chart_dict()
    assert result["A+"] == 32
    assert result["A"] == 28
    assert result["B"] == 25
    assert result["C以下"] == 15


def test_to_chart_dict_rounds_correctly() -> None:
    d = _make_dist(a_plus_rate=0.333, a_rate=0.0, b_rate=0.0, c_or_lower_rate=0.667)
    result = d.to_chart_dict()
    assert result["A+"] == 33
    assert result["C以下"] == 67


# ── immutability ─────────────────────────────────────────────────────────────

def test_grade_distribution_is_immutable() -> None:
    d = _make_dist()
    with pytest.raises(dataclasses.FrozenInstanceError):
        d.a_plus_rate = 0.99  # type: ignore[misc]


# ── from_row factory ─────────────────────────────────────────────────────────

def test_from_row_builds_from_services_shape() -> None:
    """``from_row`` consumes the exact dict shape ``grade_distribution_for``
    produces, including unused extra keys like ``a_plus_pct``."""
    row = {
        "year": "113-1",
        "a_plus_rate": 0.32,
        "a_rate": 0.28,
        "b_rate": 0.25,
        "c_or_lower_rate": 0.15,
        "a_plus_pct": 32,
    }
    d = GradeDistribution.from_row(row)
    assert d.year == "113-1"
    assert d.a_plus_rate == 0.32
    assert d.a_rate == 0.28
    assert d.b_rate == 0.25
    assert d.c_or_lower_rate == 0.15


def test_from_row_coerces_numeric_strings() -> None:
    """Defensive: if rows come back stringly typed, ``from_row`` coerces."""
    row = {
        "year": 112,  # int year
        "a_plus_rate": "0.32",
        "a_rate": "0.28",
        "b_rate": "0.25",
        "c_or_lower_rate": "0.15",
    }
    d = GradeDistribution.from_row(row)
    assert d.year == "112"
    assert d.a_plus_rate == 0.32
