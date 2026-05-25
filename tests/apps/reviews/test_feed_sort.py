"""Sort-order tests for UC-11 ReviewsFeedView.

The default feed used to sort the full ~13k NTNU catalog by ``code``, so
the first viewport was filled with 0-credit / 0-review service-learning
courses (codes ``0000079`` ... ``0000088``) and visitors assumed the
platform was dead. After the fix, courses with at least one review must
appear above any 0-review course.
"""
from __future__ import annotations

import pytest

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.reviews.models import ReviewRecord

pytestmark = pytest.mark.django_db


def _make_teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授",
        email="lin@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )


def _make_student() -> StudentRecord:
    return StudentRecord.objects.create(
        student_id="s001",
        name="黃以謙",
        department="CSIE",
        grade=2,
    )


def _make_course(code: str, teacher: TeacherRecord, credits: int = 3) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code,
        name=f"課程 {code}",
        credits=credits,
        teacher=teacher,
        category="elective",
        timeslots=[{"day": 1, "period": 3}],
        capacity=60,
    )


def test_reviewed_courses_appear_before_zero_review_courses(client) -> None:
    """A course with even one review must outrank a 0-review course
    whose code sorts alphabetically earlier — that was the bug.

    The default landing view filters out 0-review courses entirely
    (see ReviewsFeedView), so this test verifies sorting under the
    explicit ``?include_all=1`` opt-in which preserves the legacy
    catalog view.
    """
    teacher = _make_teacher()
    student = _make_student()

    # Two 0-review courses with codes that sort first alphabetically
    # (mimicking the production service-learning rows 0000079 / 0000080).
    _make_course("0000079", teacher, credits=0)
    _make_course("0000080", teacher, credits=0)
    # One reviewed course whose code sorts later.
    reviewed = _make_course("CSIE2030", teacher)
    ReviewRecord.objects.create(
        course=reviewed,
        author=student,
        semester="113-1",
        rating=4,
        body="實用",
        teaching_quality=4,
        content_depth=4,
        workload=3,
        grading_sweetness=4,
    )

    response = client.get("/reviews/?include_all=1")
    assert response.status_code == 200
    codes = [c["code"] for c in response.context["cards"]]
    assert codes[0] == "CSIE2030", (
        f"reviewed course must come first, got order: {codes[:5]}"
    )
    # The 0-review courses must still be on the page but below the reviewed one.
    assert codes.index("CSIE2030") < codes.index("0000079")
    assert codes.index("CSIE2030") < codes.index("0000080")


def test_default_view_excludes_zero_review_courses(client) -> None:
    """The default landing view (no query string) should not include
    any 0-review course — that was the new feed contract added after
    pages 200+ were observed to be all empty-rating cards."""
    teacher = _make_teacher()
    student = _make_student()
    _make_course("0000079", teacher, credits=0)
    reviewed = _make_course("CSIE2030", teacher)
    ReviewRecord.objects.create(
        course=reviewed, author=student, semester="113-1", rating=4,
        body="實用", teaching_quality=4, content_depth=4,
        workload=3, grading_sweetness=4,
    )

    response = client.get("/reviews/")
    assert response.status_code == 200
    codes = [c["code"] for c in response.context["cards"]]
    assert "0000079" not in codes
    assert "CSIE2030" in codes


def test_higher_rated_course_sorts_above_lower_rated(client) -> None:
    """Among reviewed courses with the same review_count, the one with
    the higher overall rating wins."""
    teacher = _make_teacher()
    student = _make_student()

    low = _make_course("CSIE3010", teacher)
    high = _make_course("CSIE3020", teacher)

    ReviewRecord.objects.create(
        course=low, author=student, semester="113-1", rating=2,
        body="一般", teaching_quality=2, content_depth=2,
        workload=4, grading_sweetness=2,
    )
    ReviewRecord.objects.create(
        course=high, author=student, semester="113-1", rating=5,
        body="推", teaching_quality=5, content_depth=5,
        workload=2, grading_sweetness=5,
    )

    response = client.get("/reviews/")
    codes = [c["code"] for c in response.context["cards"]]
    assert codes.index("CSIE3020") < codes.index("CSIE3010")
