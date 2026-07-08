"""F38 — the NL 甜度 (grading-sweetness) filter must actually filter.

The parsed ``grading_sweetness_min`` used to feed ``GradingSweetnessFilter``,
which read the domain ``get_grade_dist()`` stub (always 0), so every course
"rode through" and the 甜度下限 chip was a no-op. The fix routes the filter
through the real per-course ``ReviewRecord.grading_sweetness`` aggregate at
the view level (the same place rating / A+ / workload already filter),
excluding moderated (``is_hidden``) reviews.
"""
from __future__ import annotations

import pytest
from django.test import Client

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.reviews.models import ReviewRecord

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _force_rule_parser(monkeypatch):
    monkeypatch.setenv("DJANGO_NL_PROVIDER", "rules")
    monkeypatch.delenv("DJANGO_ENABLE_ML_SEARCH", raising=False)
    yield


@pytest.fixture
def teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="甜老師", email="sweet@ntnu.edu.tw", department="CSIE", title="教授",
    )


@pytest.fixture
def student() -> StudentRecord:
    return StudentRecord.objects.create(
        student_id="sw01", name="評分生", department="CSIE", grade=2,
    )


def _course(teacher: TeacherRecord, code: str, name: str) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=name, credits=3, teacher=teacher,
        category="elective", timeslots=[{"day": 1, "period": 3}],
    )


def _review(course, student, sweetness, *, hidden=False) -> None:
    ReviewRecord.objects.create(
        course=course, author=student, semester="113-1", rating=4, body="x",
        teaching_quality=3, content_depth=3, workload=3,
        grading_sweetness=sweetness, is_hidden=hidden,
    )


def test_high_sweetness_query_returns_only_sweet_courses(
    teacher: TeacherRecord, student: StudentRecord,
) -> None:
    sweet = _course(teacher, "SW1", "甜課")
    strict = _course(teacher, "SW2", "硬課")
    # sweet: avg grading_sweetness 5.0 (>= 甜 threshold 4.0)
    _review(sweet, student, 5)
    _review(sweet, student, 5)
    # strict: avg grading_sweetness 2.0 (< 4.0) — must be filtered out
    _review(strict, student, 2)
    _review(strict, student, 2)

    codes = {
        c.code for c in Client().get("/search/nl/?q=甜的課").context["results"]
    }
    assert "SW1" in codes
    assert "SW2" not in codes


def test_sweetness_aggregate_excludes_hidden_reviews(
    teacher: TeacherRecord, student: StudentRecord,
) -> None:
    """A course kept low by its visible reviews must not be rescued into a
    高甜度 query by moderated (hidden) high-sweetness reviews."""
    course = _course(teacher, "SW3", "被檢舉課")
    _review(course, student, 2)  # visible → avg 2.0
    for _ in range(3):
        _review(course, student, 5, hidden=True)  # excluded from aggregate

    codes = {
        c.code for c in Client().get("/search/nl/?q=甜的課").context["results"]
    }
    # Visible avg is 2.0 < 4.0; hidden 5s are ignored, so the course stays out.
    assert "SW3" not in codes


def test_sweetness_chip_still_displayed(
    teacher: TeacherRecord, student: StudentRecord,
) -> None:
    """The 甜度下限 chip is still surfaced (the filter now works, not removed)."""
    sweet = _course(teacher, "SW4", "甜課")
    _review(sweet, student, 5)
    labels = {
        chip["label"]
        for chip in Client().get("/search/nl/?q=甜的課").context[
            "parsed_filters_display"
        ]
    }
    assert "甜度下限" in labels
