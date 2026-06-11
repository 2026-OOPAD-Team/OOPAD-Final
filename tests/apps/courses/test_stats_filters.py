"""View-level stats filters + real review aggregates (full-review fixes).

The A+ / workload / rating chips previously read the domain stubs
(``get_grade_dist`` / ``get_avg_rating`` always 0), which made A+ filter
everything out, workload filter nothing, the rating chip a no-op, and
every card display 0.0. These tests pin the stats-based behaviour.
"""
from __future__ import annotations

import pytest

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.courses.views import _safe_float
from apps.reviews.models import GradeDistributionRecord, ReviewRecord

pytestmark = pytest.mark.django_db


def _teacher() -> TeacherRecord:
    t, _ = TeacherRecord.objects.get_or_create(
        email="stats-t@ntnu.edu.tw",
        defaults={"name": "T", "department": "CSIE"},
    )
    return t


def _course(code: str, name: str = "") -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=name or f"課程{code}", credits=3,
        category="elective", teacher=_teacher(),
        timeslots=[{"day": 1, "period": 3}],
    )


def _review(course: CourseRecord, *, rating: int, workload: int = 3) -> None:
    student, _ = StudentRecord.objects.get_or_create(
        student_id="stats-s1",
        defaults={"name": "S", "department": "CSIE", "grade": 2},
    )
    ReviewRecord.objects.create(
        course=course, author=student, semester="113-1",
        rating=rating, body="x", teaching_quality=rating,
        content_depth=rating, workload=workload, grading_sweetness=rating,
    )


def test_aplus_chip_keeps_unknown_and_filters_low(client):
    high = _course("APL1", "高A+")
    low = _course("APL2", "低A+")
    _course("APL3", "無資料")  # no grade data
    # Rates are 0-1 fractions, per the model convention.
    GradeDistributionRecord.objects.create(
        course=high, year="113-1", a_plus_rate=0.45,
        a_rate=0.30, b_rate=0.20, c_or_lower_rate=0.05,
    )
    GradeDistributionRecord.objects.create(
        course=low, year="113-1", a_plus_rate=0.10,
        a_rate=0.30, b_rate=0.40, c_or_lower_rate=0.20,
    )
    response = client.get("/search/?min_a_plus_pct=30")
    codes = [c["code"] for c in response.context["results_cards"]]
    assert "APL1" in codes
    assert "APL2" not in codes
    assert "APL3" in codes  # no grade data → inclusive pass-through


def test_workload_chip_keeps_unreviewed_and_filters_heavy(client):
    light = _course("WL1", "輕負擔")
    heavy = _course("WL2", "重負擔")
    _course("WL3", "無評價")  # unreviewed
    _review(light, rating=4, workload=2)
    _review(heavy, rating=4, workload=5)
    response = client.get("/search/?max_workload=3.5")
    codes = [c["code"] for c in response.context["results_cards"]]
    assert "WL1" in codes
    assert "WL2" not in codes
    assert "WL3" in codes


def test_rating_chip_filters_rated_below_threshold(client):
    good = _course("RT1", "好課")
    bad = _course("RT2", "雷課")
    _course("RT3", "未評")  # unrated
    _review(good, rating=5)
    _review(bad, rating=2)
    response = client.get("/search/?min_rating=4.0")
    codes = [c["code"] for c in response.context["results_cards"]]
    assert "RT1" in codes
    assert "RT2" not in codes
    assert "RT3" in codes


def test_card_shows_real_review_average(client):
    rated = _course("CARD1", "有評價")
    _review(rated, rating=5)
    _review(rated, rating=4)
    response = client.get("/search/?q=有評價")
    card = next(
        c for c in response.context["results_cards"] if c["code"] == "CARD1"
    )
    assert card["rating"] == 4.5
    assert card["rating_teach"] == 4.5


def test_default_rating_sort_puts_reviewed_first(client):
    top = _course("SORT1", "高分")
    mid = _course("SORT2", "中分")
    _course("SORT3", "未評")
    _review(top, rating=5)
    _review(mid, rating=3)
    response = client.get("/search/")
    codes = [c["code"] for c in response.context["results_cards"]]
    assert codes.index("SORT1") < codes.index("SORT2")
    assert codes.index("SORT2") < codes.index("SORT3")


def test_non_numeric_float_params_do_not_500(client):
    _course("SAFE1")
    for param in ("min_rating=abc", "min_a_plus_pct=abc", "max_workload=abc"):
        response = client.get(f"/search/?{param}")
        assert response.status_code == 200, param


def test_safe_float_contract():
    assert _safe_float("3.5", 0.0) == 3.5
    assert _safe_float("abc", 0.0) == 0.0
    assert _safe_float(None, None) is None
    assert _safe_float("", 1.0) == 1.0
