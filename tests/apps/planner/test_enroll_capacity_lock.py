"""P20: the 容量 gate must not be a check-then-write race.

``EnrollView._eligibility_gate`` counts this term's ENROLLED rows for the
course and compares them against ``CourseRecord.capacity``; ``_write_enrolled``
then adds one. Nothing tied the two together: no ``transaction.atomic``, no
``select_for_update``, and ``ATOMIC_REQUESTS`` is unset. Production runs three
gunicorn workers, so two students posting 直接選課 for the last seat both read
a count below capacity, both pass the gate and both write — the course ends up
over capacity while the UI keeps promising 名額已滿.

A real thread race is not reproducible on the in-memory SQLite the suite runs
on (SQLite ignores ``SELECT ... FOR UPDATE`` entirely), so these tests pin the
*structure* the fix has to have instead of the outcome it produces on
Postgres: the capacity count and the enrolment write must happen inside one
transaction the view opened, and that transaction must be holding a row lock
on the ``CourseRecord`` that owns the capacity number. They also pin the lock
SCOPE — 套用方案 must take one lock per course rather than holding a single
lock across its whole loop, which would serialize unrelated courses.

What these tests do NOT prove: that Postgres actually blocks the second
writer. That follows from ``select_for_update`` on the row both contenders
must read, but only a real Postgres run can demonstrate it.
"""
from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.db.models.query import QuerySet
from django.test import Client
from django.urls import reverse

from apps.core import semester as current_semester
from apps.core.models import (
    CourseOffering,
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.planner import views as planner_views
from apps.planner.models import TimetableVersionRecord

pytestmark = pytest.mark.django_db

ENROLL_URL = "/planner/enroll/"


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授", email="lock@example.edu", department="CSIE", title="教授",
    )


def _course(teacher, code: str, name: str, *, capacity=40, timeslots=None) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code,
        name=name,
        credits=3,
        teacher=teacher,
        category="elective",
        timeslots=timeslots if timeslots is not None else [{"day": 1, "period": 3}],
        capacity=capacity,
    )


def _offer(course: CourseRecord) -> CourseOffering:
    return CourseOffering.objects.create(
        school=course.school,
        year=current_semester.YEAR,
        term=current_semester.TERM,
        serial_number=course.code,
        course_code=course.code,
        name=course.name,
        credits=course.credits,
        category=course.category,
    )


def _student_logged_in(client: Client, sid: str = "lock01") -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id=sid, name="選課學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def _atomic_depth() -> int:
    """Nesting depth of the current transaction (savepoints held)."""
    return len(connection.savepoint_ids)


class _Trace:
    """Ordered (event, subject, atomic-depth) log of the enrolment path."""

    def __init__(self) -> None:
        self.events: list[tuple[str, str, int]] = []

    def kinds(self) -> list[tuple[str, str]]:
        return [(kind, subject) for kind, subject, _depth in self.events]

    def depth_of(self, kind: str) -> int:
        for event_kind, _subject, depth in self.events:
            if event_kind == kind:
                return depth
        raise AssertionError(f"no {kind!r} event was recorded: {self.events}")


@pytest.fixture
def trace(monkeypatch) -> _Trace:
    """Record every row lock, capacity gate and enrolment write, in order."""
    recorded = _Trace()

    original_lock = QuerySet.select_for_update

    def spy_select_for_update(self, *args, **kwargs):
        recorded.events.append(("lock", self.model.__name__, _atomic_depth()))
        return original_lock(self, *args, **kwargs)

    monkeypatch.setattr(QuerySet, "select_for_update", spy_select_for_update)

    original_gate = planner_views.EnrollView._eligibility_gate

    def spy_gate(record, student_record):
        recorded.events.append(("gate", record.code, _atomic_depth()))
        return original_gate(record, student_record)

    monkeypatch.setattr(
        planner_views.EnrollView, "_eligibility_gate", staticmethod(spy_gate),
    )

    original_write = planner_views._write_enrolled

    def spy_write(student_record, record):
        recorded.events.append(("write", record.code, _atomic_depth()))
        return original_write(student_record, record)

    monkeypatch.setattr(planner_views, "_write_enrolled", spy_write)
    return recorded


# --- 直接選課 ------------------------------------------------------------


def test_enroll_gate_and_write_share_one_locked_transaction(client, trace):
    course = _course(_teacher(), "CSU0018", "演算法", capacity=2)
    _offer(course)
    _student_logged_in(client)

    baseline = _atomic_depth()
    response = client.post(
        ENROLL_URL,
        data=json.dumps({"course_code": course.code}),
        content_type="application/json",
    )
    assert response.status_code == 200

    kinds = [k for k in trace.kinds() if k[0] != "lock" or k[1] == "CourseRecord"]
    assert kinds[:3] == [
        ("lock", "CourseRecord"),
        ("gate", course.code),
        ("write", course.code),
    ], f"capacity count / write are not serialized behind a row lock: {kinds}"

    # Both ran inside a transaction this request opened — not in autocommit,
    # where the two statements can interleave with another worker's pair.
    assert trace.depth_of("gate") > baseline
    assert trace.depth_of("gate") == trace.depth_of("write")
    assert trace.depth_of("lock") == trace.depth_of("write")


def test_blocked_enroll_keeps_its_user_facing_message(client):
    """Locking must not change what a student sees when the seat is gone."""
    course = _course(_teacher(), "CSU0018", "演算法", capacity=1)
    _offer(course)
    other = StudentRecord.objects.create(
        student_id="lock99", name="別的學生", department="CSIE", grade=2,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=other, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    _student_logged_in(client)

    response = client.post(
        ENROLL_URL,
        data=json.dumps({"course_code": course.code}),
        content_type="application/json",
    )
    assert response.status_code == 409
    assert response.json()["error"] == "名額已滿，無法選課"
    # The blocked attempt wrote nothing, and the rollback of the gate's
    # transaction did not take the other student's row with it.
    assert StudentCourseEnrollmentRecord.objects.filter(course=course).count() == 1


# --- 套用方案 ------------------------------------------------------------


def test_apply_locks_each_course_separately(client, trace):
    """One lock per course, released before the next — never one lock held
    across the whole plan, which would serialize unrelated courses."""
    teacher = _teacher()
    student = _student_logged_in(client)
    codes = []
    for index, (code, name) in enumerate(
        [("CSU0018", "演算法"), ("CSU0013", "資料結構"), ("CSU0001", "計算機概論")],
    ):
        course = _course(
            teacher, code, name, timeslots=[{"day": 1, "period": index + 1}],
        )
        _offer(course)
        codes.append(course.code)
    TimetableVersionRecord.objects.create(
        student=student, version_id="v1", course_codes=codes, is_active=True,
    )

    response = client.post(
        reverse("planner:apply", kwargs={"version_id": "v1"}),
    )
    assert response.status_code == 302

    relevant = [
        (kind, subject) for kind, subject in trace.kinds()
        if kind in {"gate", "write"} or subject == "CourseRecord"
    ]
    expected = []
    for code in codes:
        expected += [("lock", "CourseRecord"), ("gate", code), ("write", code)]
    assert relevant == expected, (
        f"套用方案 did not lock-gate-write one course at a time: {relevant}"
    )
    assert StudentCourseEnrollmentRecord.objects.filter(
        student=student,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    ).count() == 3
