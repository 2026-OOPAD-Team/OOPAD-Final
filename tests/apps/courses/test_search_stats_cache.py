"""F17: the full-catalog search-stats pipeline is cached per data-version.

``_annotated_courses_with_stats`` used to scan CourseRecord,
GradeDistributionRecord and ReviewRecord and materialize every domain
course on EVERY search / NL-search / batch-add GET. These tests pin the
cache behaviour that removes that per-request cost:

- performance: a warm cache skips the three full-table scans (the review
  aggregation, identifiable by its ``AVG(...)`` SQL, only runs on a miss);
  a second identical search request issues strictly fewer queries.
- correctness: the cached blob returns the identical course set, order and
  chip values, excludes hidden reviews, and invalidates the moment the
  underlying data changes (new review, hidden toggle).
- isolation: warming the shared global-stats cache as one student never
  leaks that student's enrolled-course markers into another request.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from apps.core import semester as current_semester
from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.courses.views import _annotated_courses_with_stats
from apps.reviews.models import GradeDistributionRecord, ReviewRecord

pytestmark = pytest.mark.django_db


# --------------------------------------------------------------------------- #
# Fixtures / helpers
# --------------------------------------------------------------------------- #
def _teacher(email: str = "cache-t@ntnu.edu.tw") -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="快取教授", email=email, department="CSIE", title="教授",
    )


def _course(teacher: TeacherRecord, code: str, *, period: int = 3) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=f"課程{code}", credits=3, teacher=teacher,
        category="elective", timeslots=[{"day": 1, "period": period}],
        capacity=50,
    )


def _review(course, student, *, hidden: bool, rating: int) -> ReviewRecord:
    return ReviewRecord.objects.create(
        course=course, author=student, semester="114-2", rating=rating,
        body="body", teaching_quality=rating, content_depth=rating,
        workload=rating, grading_sweetness=rating, is_hidden=hidden,
    )


def _agg_queries(captured) -> int:
    """Number of captured queries that run the review AVG aggregation.

    The fingerprint uses ``COUNT`` so it never matches; only the heavy
    per-course review aggregation emits ``AVG(``. A warm cache must run
    zero of these.
    """
    return sum(1 for q in captured if "avg(" in q["sql"].lower())


# --------------------------------------------------------------------------- #
# Performance — cache hit skips the heavy aggregation
# --------------------------------------------------------------------------- #
def test_second_call_skips_heavy_aggregation_and_runs_fewer_queries():
    teacher = _teacher()
    student = StudentRecord.objects.create(
        student_id="cs001", name="學生", department="CSIE", grade=2,
    )
    for i in range(5):
        course = _course(teacher, f"CSIE30{i}0")
        _review(course, student, hidden=False, rating=4)

    with CaptureQueriesContext(connection) as first:
        _annotated_courses_with_stats()
    with CaptureQueriesContext(connection) as second:
        _annotated_courses_with_stats()

    # The first call (miss) runs the review aggregation; the second
    # (hit) must not touch it at all.
    assert _agg_queries(first.captured_queries) >= 1
    assert _agg_queries(second.captured_queries) == 0
    # And overall the warm call is strictly cheaper than the cold one.
    assert len(second.captured_queries) < len(first.captured_queries)


def test_warm_cache_query_count_is_flat_regardless_of_catalog_size():
    """A cache hit costs only the fixed fingerprint counts — independent
    of how many courses / reviews exist."""
    teacher = _teacher()
    student = StudentRecord.objects.create(
        student_id="cs002", name="學生", department="CSIE", grade=2,
    )
    for i in range(12):
        course = _course(teacher, f"MATH20{i:02d}")
        _review(course, student, hidden=False, rating=3)

    # Warm it.
    _annotated_courses_with_stats()
    with CaptureQueriesContext(connection) as hit:
        _annotated_courses_with_stats()

    # Only the fingerprint counts run on a hit (no per-course fan-out).
    # Six aggregates: course / grade / review / live-enrolment, plus the
    # current term's CourseOffering and CourseTermScheduleOverride
    # signatures, which the cards' 時段 and the time filters now read
    # through ``apps.core.term_schedule``. Flat is the property under
    # test; the bound keeps the same one-query slack it always had.
    assert _agg_queries(hit.captured_queries) == 0
    assert len(hit.captured_queries) <= 7


# --------------------------------------------------------------------------- #
# Correctness — identical output, hidden exclusion, invalidation
# --------------------------------------------------------------------------- #
def test_cache_returns_identical_courses_and_stats():
    teacher = _teacher()
    student = StudentRecord.objects.create(
        student_id="cs003", name="學生", department="CSIE", grade=2,
    )
    course = _course(teacher, "CSIE4000")
    _review(course, student, hidden=False, rating=5)
    GradeDistributionRecord.objects.create(
        course=course, year="113", a_plus_rate=0.4, a_rate=0.3,
        b_rate=0.2, c_or_lower_rate=0.1,
    )

    courses_a, stats_a = _annotated_courses_with_stats()
    courses_b, stats_b = _annotated_courses_with_stats()

    assert {c.code for c in courses_a} == {c.code for c in courses_b}
    assert stats_a == stats_b
    # The concrete chip values survive the round-trip through the cache.
    assert stats_b["CSIE4000"]["avg_rating"] == 5.0
    assert stats_b["CSIE4000"]["a_plus_pct"] == 40


def test_cache_excludes_hidden_reviews_on_hit():
    teacher = _teacher()
    student = StudentRecord.objects.create(
        student_id="cs004", name="學生", department="CSIE", grade=2,
    )
    course = _course(teacher, "CSIE4100")
    _review(course, student, hidden=False, rating=5)
    _review(course, student, hidden=True, rating=1)

    # First call primes the cache; second is served from it.
    _annotated_courses_with_stats()
    _courses, stats = _annotated_courses_with_stats()
    # Only the visible 5/5 review moves the average — the hidden 1/5 is
    # never folded in, warm cache or not.
    assert stats["CSIE4100"]["avg_rating"] == 5.0


def test_cache_invalidates_when_review_added():
    teacher = _teacher()
    student = StudentRecord.objects.create(
        student_id="cs005", name="學生", department="CSIE", grade=2,
    )
    course = _course(teacher, "CSIE4200")
    _review(course, student, hidden=False, rating=5)

    _courses, stats_before = _annotated_courses_with_stats()
    assert stats_before["CSIE4200"]["avg_rating"] == 5.0

    # A new visible review bumps the visible-review count, so the
    # fingerprint (and thus the key) changes — no stale blob is served.
    _review(course, student, hidden=False, rating=3)
    _courses, stats_after = _annotated_courses_with_stats()
    assert stats_after["CSIE4200"]["avg_rating"] == 4.0


def test_cache_invalidates_when_review_hidden():
    teacher = _teacher()
    student = StudentRecord.objects.create(
        student_id="cs006", name="學生", department="CSIE", grade=2,
    )
    course = _course(teacher, "CSIE4300")
    review = _review(course, student, hidden=False, rating=5)

    _courses, stats_before = _annotated_courses_with_stats()
    assert stats_before["CSIE4300"]["avg_rating"] == 5.0

    # Moderating the only review down drops the visible-review count to
    # zero, flipping the key; the course reads as unreviewed immediately.
    review.is_hidden = True
    review.save(update_fields=["is_hidden"])
    _courses, stats_after = _annotated_courses_with_stats()
    assert stats_after["CSIE4300"]["avg_rating"] is None


def test_cache_invalidates_on_in_place_grade_edit():
    """An in-place ``a_plus_rate`` correction (row count unchanged) must
    still flip the key — the fingerprint sums the rate column, so the
    edit is visible immediately rather than only after the TTL."""
    teacher = _teacher()
    course = _course(teacher, "CSIE4500")
    row = GradeDistributionRecord.objects.create(
        course=course, year="113", a_plus_rate=0.0, a_rate=0.4,
        b_rate=0.4, c_or_lower_rate=0.2,
    )

    _courses, stats_before = _annotated_courses_with_stats()
    assert stats_before["CSIE4500"]["a_plus_pct"] == 0

    row.a_plus_rate = 0.42
    row.save(update_fields=["a_plus_rate"])
    _courses, stats_after = _annotated_courses_with_stats()
    assert stats_after["CSIE4500"]["a_plus_pct"] == 42


def test_cache_invalidates_on_in_place_review_score_edit():
    """Editing a review score in place (count unchanged) invalidates too."""
    teacher = _teacher()
    student = StudentRecord.objects.create(
        student_id="cs009", name="學生", department="CSIE", grade=2,
    )
    course = _course(teacher, "CSIE4600")
    review = _review(course, student, hidden=False, rating=5)

    _courses, before = _annotated_courses_with_stats()
    assert before["CSIE4600"]["avg_rating"] == 5.0

    review.rating = 1
    review.save(update_fields=["rating"])
    _courses, after = _annotated_courses_with_stats()
    assert after["CSIE4600"]["avg_rating"] == 1.0


def test_cache_invalidates_when_course_added():
    teacher = _teacher()
    _course(teacher, "CSIE4400")

    courses_before, _stats = _annotated_courses_with_stats()
    assert {c.code for c in courses_before} == {"CSIE4400"}

    _course(teacher, "CSIE4401")
    courses_after, _stats = _annotated_courses_with_stats()
    assert {c.code for c in courses_after} == {"CSIE4400", "CSIE4401"}


# --------------------------------------------------------------------------- #
# End-to-end view: fewer queries + identical results across requests
# --------------------------------------------------------------------------- #
def test_search_view_second_request_issues_fewer_queries():
    teacher = _teacher()
    student = StudentRecord.objects.create(
        student_id="cs007", name="學生", department="CSIE", grade=2,
    )
    for i in range(6):
        course = _course(teacher, f"CSIE50{i}0")
        _review(course, student, hidden=False, rating=4)

    client = Client()
    with CaptureQueriesContext(connection) as first:
        r1 = client.get("/search/", {"q": "課程"})
    with CaptureQueriesContext(connection) as second:
        r2 = client.get("/search/", {"q": "課程"})

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert _agg_queries(first.captured_queries) >= 1
    assert _agg_queries(second.captured_queries) == 0
    assert len(second.captured_queries) < len(first.captured_queries)


def test_search_view_results_identical_before_after_cache():
    teacher = _teacher()
    student = StudentRecord.objects.create(
        student_id="cs008", name="學生", department="CSIE", grade=2,
    )
    for i in range(4):
        course = _course(teacher, f"CSIE60{i}0", period=i + 1)
        _review(course, student, hidden=False, rating=5 - i)
        GradeDistributionRecord.objects.create(
            course=course, year="113", a_plus_rate=(i + 1) / 10,
            a_rate=0.2, b_rate=0.2, c_or_lower_rate=0.2,
        )

    client = Client()
    params = {"q": "課程", "sort": "rating"}
    cards_1 = client.get("/search/", params).context["results_cards"]
    cards_2 = client.get("/search/", params).context["results_cards"]

    # Same courses, same order, same chip numbers — the cache changes
    # nothing the user can observe.
    assert [c["code"] for c in cards_1] == [c["code"] for c in cards_2]
    assert [c["rating"] for c in cards_1] == [c["rating"] for c in cards_2]
    assert [c["a_plus_pct"] for c in cards_1] == [c["a_plus_pct"] for c in cards_2]
    assert [c["enrolled"] for c in cards_1] == [c["enrolled"] for c in cards_2]


# --------------------------------------------------------------------------- #
# Isolation — the shared cache never carries per-user markers
# --------------------------------------------------------------------------- #
def _login_student(sid: str) -> StudentRecord:
    record = StudentRecord.objects.create(
        student_id=sid, name=f"學生{sid}", department="CSIE", grade=2,
    )
    User.objects.create_user(username=sid, password="x")
    return record


def test_warm_cache_does_not_leak_enrolled_markers_between_users():
    teacher = _teacher()
    course = _course(teacher, "CSIE7000")
    enrolled_student = _login_student("owner01")
    other_student = _login_student("other02")  # noqa: F841 — used via login

    StudentCourseEnrollmentRecord.objects.create(
        student=enrolled_student, course=course,
        # The per-user 已選 marker reads the CURRENT-term active schedule.
        semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )

    # Student A (enrolled) warms the shared global-stats cache.
    client_a = Client()
    client_a.login(username="owner01", password="x")
    ctx_a = client_a.get("/search/").context
    assert {c.code for c in ctx_a["enrolled_courses"]} == {"CSIE7000"}

    # Student B reads from the SAME warm cache but must see their own
    # (empty) enrollment set — the per-user markers live outside the cache.
    client_b = Client()
    client_b.login(username="other02", password="x")
    ctx_b = client_b.get("/search/").context
    assert list(ctx_b["enrolled_courses"]) == []
