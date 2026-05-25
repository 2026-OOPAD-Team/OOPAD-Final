"""MySchedulesView query-count contract.

Pins UC-5 supporting (``/planner/my/``) to issue a constant number of
``CourseRecord`` lookups regardless of how many
``TimetableVersionRecord`` rows the student has saved. The previous
shape ran ``CourseRecord.filter(code__in=...)`` once per saved version
inside the loop — N saved versions meant N+1 queries.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.core.models import (
    CourseRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.planner.models import TimetableVersionRecord

pytestmark = pytest.mark.django_db


def _make_student(sid: str = "41143203s") -> StudentRecord:
    return StudentRecord.objects.create(
        student_id=sid,
        name="測試學生",
        department="CSIE",
        grade=2,
    )


def _make_course(code: str) -> CourseRecord:
    teacher, _ = TeacherRecord.objects.get_or_create(
        email=f"t-{code.lower()}@scraped.ntnu.edu.tw",
        defaults={"name": "T", "department": "CSIE"},
    )
    return CourseRecord.objects.create(
        code=code,
        name=f"Course {code}",
        credits=3,
        category="elective",
        teacher=teacher,
    )


def _login(client, student: StudentRecord) -> None:
    user = User.objects.create_user(
        username=student.student_id, password="demo1234",
    )
    client.force_login(user)


def _count_course_lookups(queries) -> int:
    """Return how many queries hit ``core_courserecord``."""
    return sum(
        1 for q in queries
        if "core_courserecord" in q["sql"].lower()
        and q["sql"].lstrip().lower().startswith("select")
    )


def test_my_schedules_course_lookup_does_not_scale_with_version_count(client):
    """A student with N saved versions issues O(1) CourseRecord lookups.

    Before the fix this view ran
    ``CourseRecord.filter(code__in=v.course_codes)`` once per saved
    version. The fix collects every referenced code up front and
    bulk-loads them in a single query.
    """
    student = _make_student()
    _login(client, student)

    # Seed three courses shared across versions.
    course_a = _make_course("CSIE3220")
    course_b = _make_course("MATH2010")
    course_c = _make_course("CSIE3001")

    # 10 saved versions, each pulling from the same code pool.
    for i in range(10):
        TimetableVersionRecord.objects.create(
            student=student,
            version_id=f"v{i}",
            course_codes=[course_a.code, course_b.code, course_c.code],
            is_active=(i == 0),
        )

    url = reverse("planner:my-schedules")
    with CaptureQueriesContext(connection) as ctx:
        response = client.get(url)
    assert response.status_code == 200

    course_lookups = _count_course_lookups(ctx.captured_queries)
    # Allowed: a handful of CourseRecord SELECTs across the whole view
    # (enrolled rows, grid cell rendering, the bulk version load). What
    # we explicitly forbid is "one per saved version" — at 10 versions
    # the pre-fix shape produced ~10 extra lookups. Anything below that
    # ceiling confirms we collapsed the per-iteration query.
    assert course_lookups < 10, (
        f"MySchedulesView ran {course_lookups} CourseRecord queries — "
        "the N+1 over saved versions seems to be back."
    )


def test_my_schedules_query_count_does_not_grow_with_versions(client):
    """Adding 5 more versions must not add ~5 more queries.

    A stricter restatement of the contract: the delta between
    "1 saved version" and "11 saved versions" should be bounded
    (ideally zero, since the bulk fetch is a single round trip).
    """
    student = _make_student()
    _login(client, student)
    course_a = _make_course("CSIE3220")
    course_b = _make_course("MATH2010")

    TimetableVersionRecord.objects.create(
        student=student,
        version_id="v0",
        course_codes=[course_a.code, course_b.code],
        is_active=True,
    )

    url = reverse("planner:my-schedules")
    with CaptureQueriesContext(connection) as baseline_ctx:
        client.get(url)
    baseline = _count_course_lookups(baseline_ctx.captured_queries)

    # Add 10 more versions.
    for i in range(1, 11):
        TimetableVersionRecord.objects.create(
            student=student,
            version_id=f"v{i}",
            course_codes=[course_a.code, course_b.code],
        )

    with CaptureQueriesContext(connection) as scaled_ctx:
        client.get(url)
    scaled = _count_course_lookups(scaled_ctx.captured_queries)

    # The bulk fetch path means the count stays flat; allow at most
    # a tiny constant difference for unrelated subsystems (e.g. the
    # grid-cell render touching CourseRecord once more).
    assert scaled - baseline <= 2, (
        f"CourseRecord queries scaled from {baseline} to {scaled} when "
        "version count grew from 1 to 11 — that looks like N+1."
    )
