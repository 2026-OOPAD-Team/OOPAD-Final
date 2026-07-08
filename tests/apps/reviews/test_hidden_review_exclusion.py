"""B3 hidden-review exclusion — a moderated (is_hidden=True) review must
not surface at any user-facing entry point, nor in any rating / A+
aggregate.

Covered entry points:
- reviews course_detail review list + 4-dim aggregate
- reviews feed course-card aggregate (rating + review count)
- courses home 最近評價 snapshot
- courses search-card stats (_annotated_courses_with_stats)
- teacher dashboard review stats
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.reviews.models import ReviewRecord

pytestmark = pytest.mark.django_db

VISIBLE_BODY = "VISIBLE_REVIEW_TEXT_ok"
HIDDEN_BODY = "HIDDEN_REVIEW_TEXT_should_never_show"


def _seed():
    teacher = TeacherRecord.objects.create(
        name="陳教授", email="hide-t@ntnu.edu.tw", department="CSIE", title="教授",
    )
    student = StudentRecord.objects.create(
        student_id="hd001", name="評價學生", department="CSIE", grade=2,
    )
    course = CourseRecord.objects.create(
        code="CSIE2050", name="計算機組織", credits=3,
        teacher=teacher, category="required",
        timeslots=[{"day": 1, "period": 3}], capacity=60,
    )
    return teacher, student, course


def _review(course, student, *, hidden: bool, rating: int, body: str) -> ReviewRecord:
    return ReviewRecord.objects.create(
        course=course, author=student, semester="113-1", rating=rating,
        body=body, teaching_quality=rating, content_depth=rating,
        workload=rating, grading_sweetness=rating, is_hidden=hidden,
    )


def test_hidden_review_absent_from_course_detail_list(client):
    _t, student, course = _seed()
    _review(course, student, hidden=False, rating=5, body=VISIBLE_BODY)
    _review(course, student, hidden=True, rating=1, body=HIDDEN_BODY)
    response = client.get(f"/reviews/{course.code}/")
    html = response.content.decode("utf-8")
    assert VISIBLE_BODY in html
    assert HIDDEN_BODY not in html
    assert response.context["review_count"] == 1


def test_course_with_only_hidden_review_returns_to_wanted_board(client):
    """A course whose only review is hidden should count as unreviewed and
    reappear on the 徵求評價 board (its review_count must exclude hidden)."""
    _t, student, course = _seed()
    _review(course, student, hidden=True, rating=5, body=HIDDEN_BODY)
    response = client.get(reverse("reviews:wanted"))
    assert response.status_code == 200
    assert course.code in response.content.decode("utf-8")


def test_hidden_review_excluded_from_course_detail_aggregate(client):
    _t, student, course = _seed()
    _review(course, student, hidden=False, rating=5, body=VISIBLE_BODY)
    _review(course, student, hidden=True, rating=1, body=HIDDEN_BODY)
    response = client.get(f"/reviews/{course.code}/")
    agg = response.context["rating_aggregate"]
    # Only the visible 5/5 review counts.
    assert agg["sample_size"] == 1
    assert agg["overall"] == 5.0
    assert agg["teaching_quality"] == 5.0


def test_hidden_review_excluded_from_feed_aggregate(client):
    _t, student, course = _seed()
    _review(course, student, hidden=False, rating=5, body=VISIBLE_BODY)
    _review(course, student, hidden=True, rating=1, body=HIDDEN_BODY)
    response = client.get(reverse("reviews:feed"))
    cards = {c["code"]: c for c in response.context["cards"]}
    assert course.code in cards
    assert cards[course.code]["review_count"] == 1
    assert cards[course.code]["rating_overall"] == 5.0


def test_course_with_only_hidden_reviews_drops_from_default_feed(client):
    _t, student, course = _seed()
    _review(course, student, hidden=True, rating=3, body=HIDDEN_BODY)
    response = client.get(reverse("reviews:feed"))
    codes = {c["code"] for c in response.context["cards"]}
    assert course.code not in codes


def test_hidden_review_absent_from_home_snapshot(client):
    _t, student, course = _seed()
    _review(course, student, hidden=False, rating=5, body=VISIBLE_BODY)
    _review(course, student, hidden=True, rating=1, body=HIDDEN_BODY)
    response = client.get(reverse("courses:home"))
    html = response.content.decode("utf-8")
    assert HIDDEN_BODY not in html


def test_hidden_review_excluded_from_search_stats(client):
    from apps.courses.views import _annotated_courses_with_stats

    _t, student, course = _seed()
    _review(course, student, hidden=False, rating=5, body=VISIBLE_BODY)
    _review(course, student, hidden=True, rating=1, body=HIDDEN_BODY)
    _courses, stats = _annotated_courses_with_stats()
    assert stats[course.code]["avg_rating"] == 5.0


def test_hidden_review_excluded_from_teacher_dashboard(client):
    teacher, student, course = _seed()
    _review(course, student, hidden=False, rating=5, body=VISIBLE_BODY)
    _review(course, student, hidden=True, rating=1, body=HIDDEN_BODY)
    user = User.objects.create_user(
        username=teacher.email, email=teacher.email,
        password="x", is_staff=True,
    )
    client.force_login(user)
    response = client.get(reverse("teacher:dashboard"))
    assert response.status_code == 200
    assert response.context["review_count"] == 1
    assert response.context["review_statistics"]["teaching_quality"] == 5.0
