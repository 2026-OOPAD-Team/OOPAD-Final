"""F12 — the teacher-side overall rating must mean the same thing as the
student-side headline.

Before the fix, ``TeacherDashboardView`` and ``TeacherProfileView`` built
their headline ``overall_rating`` from ``(teaching_quality + content_depth
+ grading_sweetness) / 3`` while every student surface (reviews feed,
course detail, search card) averages the explicit ``ReviewRecord.rating``
field. The two formulas diverge by up to ~1.0 for the same course, so a
teacher's own dashboard disagreed with the public course page.

These tests pin the teacher headline to the same ``rating`` average the
student ``aggregate_ratings`` uses, and confirm the aggregate excludes
moderated (``is_hidden``) reviews.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.reviews.models import ReviewRecord
from apps.reviews.services import aggregate_ratings


@pytest.fixture
def teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="王教授", email="unify@ntnu.edu.tw", department="CSIE", title="教授",
    )


@pytest.fixture(autouse=True)
def teacher_login(client, teacher: TeacherRecord):
    user = User.objects.create_user(
        username=teacher.email, email=teacher.email, password="pw",
    )
    client.force_login(user)
    return user


@pytest.fixture
def course(teacher: TeacherRecord) -> CourseRecord:
    return CourseRecord.objects.create(
        code="UNIFY01", name="一致課", credits=3, teacher=teacher,
        category="elective", timeslots=[{"day": 1, "period": 3}],
    )


@pytest.fixture
def reviews(course: CourseRecord) -> None:
    """Reviews whose explicit rating diverges hard from the dim mean.

    rating avg = (4 + 4) / 2 = 4.0
    (teaching + content + grading)/3 mean = (1 + 1 + 1)/3 = 1.0
    A hidden 1-star review must not drag either number down.
    """
    student = StudentRecord.objects.create(
        student_id="u01", name="評分生", department="CSIE", grade=2,
    )
    for rating in (4, 4):
        ReviewRecord.objects.create(
            course=course, author=student, semester="113-1", rating=rating,
            body="x", teaching_quality=1, content_depth=1, workload=1,
            grading_sweetness=1,
        )
    # Moderated review — excluded from every aggregate.
    ReviewRecord.objects.create(
        course=course, author=student, semester="113-1", rating=1,
        body="hidden", teaching_quality=1, content_depth=1, workload=1,
        grading_sweetness=1, is_hidden=True,
    )


def _student_overall(course: CourseRecord) -> float:
    visible = ReviewRecord.objects.filter(course=course, is_hidden=False)
    return aggregate_ratings(visible)["overall"]


@pytest.mark.django_db
def test_dashboard_overall_matches_student_rating_average(
    client, course: CourseRecord, reviews: None,
) -> None:
    response = client.get(reverse("teacher:dashboard"))
    assert response.status_code == 200
    dashboard_overall = response.context["overall_rating"]

    # Equal to the student-side headline (explicit rating average, 4.0).
    assert dashboard_overall == _student_overall(course)
    assert dashboard_overall == 4.0
    # NOT the retired (teaching+content+grading)/3 composite (1.0).
    assert dashboard_overall != 1.0


@pytest.mark.django_db
def test_public_profile_overall_matches_student_rating_average(
    client, teacher: TeacherRecord, course: CourseRecord, reviews: None,
) -> None:
    response = client.get(
        reverse("teacher:profile", kwargs={"teacher_id": teacher.pk}),
    )
    assert response.status_code == 200
    profile_overall = response.context["overall_rating"]

    assert profile_overall == _student_overall(course)
    assert profile_overall == 4.0
    assert profile_overall != 1.0


@pytest.mark.django_db
def test_public_profile_headline_matches_its_own_course_row(
    client, teacher: TeacherRecord, course: CourseRecord, reviews: None,
) -> None:
    """Single-page consistency: the headline and the per-course row must
    use the same formula (both the explicit rating average)."""
    response = client.get(
        reverse("teacher:profile", kwargs={"teacher_id": teacher.pk}),
    )
    headline = response.context["overall_rating"]
    course_rows = response.context["course_rows"]
    row = next(r for r in course_rows if r["code"] == course.code)
    assert headline == row["avg_rating"]
