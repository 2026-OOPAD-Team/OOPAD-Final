"""The course headline rating must mean the same thing everywhere.

The reviews feed card showed ``Avg(ReviewRecord.rating)`` while the course
detail page synthesised its headline from ``(teach+content+grading)/3``,
so the same course silently shifted by up to ~0.5 between the two screens
a student uses to compare courses. ``aggregate_ratings`` (the detail
source) now uses the explicit ``rating`` average — the same basis as the
feed and its sort.
"""
from __future__ import annotations

import pytest
from django.db.models import Avg

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.reviews.models import ReviewRecord
from apps.reviews.services import aggregate_ratings


def _review(**overrides) -> ReviewRecord:
    """Unsaved ReviewRecord — aggregate_ratings only reads attributes."""
    fields = {
        "rating": 5,
        "teaching_quality": 3,
        "content_depth": 3,
        "workload": 1,
        "grading_sweetness": 3,
    }
    fields.update(overrides)
    return ReviewRecord(**fields)


def test_overall_is_the_explicit_rating_average_not_a_dimension_mean() -> None:
    rows = [_review(rating=5), _review(rating=4)]
    agg = aggregate_ratings(rows)
    # Headline overall == mean of the explicit rating field (4.5), the
    # same basis the feed card and feed sort use.
    assert agg["overall"] == 4.5
    # The retired synthetic (teach+content+grading)/3 would be 3.0 — the
    # two formulas genuinely diverge, so this pins the new basis.
    assert agg["overall"] != 3.0


def test_empty_reviews_keep_zero_overall() -> None:
    agg = aggregate_ratings([])
    assert agg["overall"] == 0.0
    assert agg["sample_size"] == 0


@pytest.mark.django_db
def test_detail_overall_matches_feed_avg_rating() -> None:
    teacher = TeacherRecord.objects.create(
        name="林教授", email="rc@ntnu.edu.tw", department="CSIE", title="教授",
    )
    course = CourseRecord.objects.create(
        code="RC0001", name="一致性測試", credits=3, teacher=teacher,
        category="elective", timeslots=[{"day": 1, "period": 3}],
    )
    student = StudentRecord.objects.create(
        student_id="rc01", name="評分學生", department="CSIE", grade=2,
    )
    for rating, teach in ((5, 4), (4, 3), (4, 5)):
        ReviewRecord.objects.create(
            course=course, author=student, semester="113-1",
            rating=rating, body="x", teaching_quality=teach,
            content_depth=3, workload=2, grading_sweetness=3,
        )
    # Feed headline basis (ReviewsFeedView annotates avg_rating, rounds 1dp).
    feed_overall = round(
        ReviewRecord.objects.filter(course=course).aggregate(
            a=Avg("rating"),
        )["a"],
        1,
    )
    detail = aggregate_ratings(ReviewRecord.objects.filter(course=course))
    assert detail["overall"] == feed_overall
