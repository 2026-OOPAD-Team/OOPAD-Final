"""直接選課 must take the course OUT of the candidate pool.

A pooled candidate that got enrolled used to stay in
``CandidatePoolRecord`` forever: PlannerView re-emitted it on every load,
the React client only skipped it when RENDERING the chip, and the
combination generator still built variations from it — so every
combination conflicted with the enrolled copy of the same course and the
可行方案組合 section emptied out and stayed empty across reloads. The
invisible entry also kept consuming one of the ``MAX_POOL_COURSES``
slots with no UI to remove it.

These tests pin the disjointness invariant: a course that becomes a real
enrollment is no longer a candidate.
"""
from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.core import semester as current_semester
from apps.core.models import (
    CourseOffering,
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.planner.candidate_groups import MAX_POOL_COURSES
from apps.planner.models import CandidatePoolRecord

pytestmark = pytest.mark.django_db

ADD_URL = "/planner/candidates/add/"
ENROLL_URL = "/planner/enroll/"


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授", email="poolsync@example.edu", department="CSIE",
        title="教授",
    )


def _course(teacher, code, name, timeslots) -> CourseRecord:
    course = CourseRecord.objects.create(
        code=code, name=name, credits=3, teacher=teacher,
        category="elective", timeslots=timeslots, capacity=40,
    )
    # F16 offered-this-term gate — every course here must be enrollable.
    CourseOffering.objects.create(
        school=course.school,
        year=current_semester.YEAR,
        term=current_semester.TERM,
        serial_number=course.code,
        course_code=course.code,
        name=course.name,
        credits=course.credits,
        category=course.category,
    )
    return course


def _student_logged_in(client: Client) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="ps001", name="候補學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def _pool_codes(student: StudentRecord) -> list[str]:
    record = CandidatePoolRecord.objects.filter(student=student).first()
    return [e["code"] for e in (record.entries if record else [])]


def _pool_group_ids(student: StudentRecord) -> list[str]:
    record = CandidatePoolRecord.objects.filter(student=student).first()
    return [g["id"] for g in (record.groups if record else [])]


def _enroll_json(client: Client, code: str):
    return client.post(
        ENROLL_URL,
        data=json.dumps({"course_code": code}),
        content_type="application/json",
    )


def _planner_bucket_codes(client: Client) -> list[str]:
    response = client.get("/planner/")
    assert response.status_code == 200
    payload = json.loads(response.context["planner_payload"])
    return [c for b in payload["candidate_buckets"] for c in b["candidates"]]


def test_enroll_removes_the_course_from_the_pool(client):
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI1002", "音樂導論", [{"day": 4, "period": 8}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    client.post(ADD_URL, {"course_code": "GEAI1002"})

    assert _enroll_json(client, "GEAI1001").status_code == 200

    # Gone from the pool, and the group it drained is reclaimed — the
    # other candidate is untouched.
    assert _pool_codes(student) == ["GEAI1002"]
    assert len(_pool_group_ids(student)) == 1


def test_enroll_response_returns_the_updated_pool(client):
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI1002", "音樂導論", [{"day": 4, "period": 8}])
    _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    client.post(ADD_URL, {"course_code": "GEAI1002"})

    body = _enroll_json(client, "GEAI1001").json()

    codes = [c for b in body["buckets"] for c in b["candidates"]]
    assert codes == ["GEAI1002"]
    assert len(body["groups"]) == 1


def test_pooled_candidate_is_gone_after_a_reload(client):
    """PlannerView must not re-emit the enrolled course as a candidate."""
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})

    assert _enroll_json(client, "GEAI1001").status_code == 200

    assert _planner_bucket_codes(client) == []


def test_repeat_enroll_purges_a_stale_pool_entry(client):
    """The idempotent already-enrolled path must reconcile the pool too."""
    course = _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )

    body = _enroll_json(client, "GEAI1001").json()

    assert body["already_enrolled"] is True
    assert _pool_codes(student) == []


def test_enrolling_frees_a_slot_under_the_pool_limit(client):
    """The 12-course cap must count only courses still in the pool."""
    teacher = _teacher()
    for i in range(MAX_POOL_COURSES):
        _course(
            teacher, f"POOL{i:04d}", f"候選課 {i}",
            [{"day": 1 + i % 5, "period": 1 + i // 5}],
        )
    _course(teacher, "EXTRA001", "額外課程", [{"day": 5, "period": 9}])
    student = _student_logged_in(client)
    for i in range(MAX_POOL_COURSES):
        client.post(ADD_URL, {"course_code": f"POOL{i:04d}"})
    assert len(_pool_codes(student)) == MAX_POOL_COURSES

    # Enrolling one pooled course frees its slot.
    assert _enroll_json(client, "POOL0000").status_code == 200
    response = client.post(ADD_URL, {"course_code": "EXTRA001"})

    assert response.status_code == 302
    assert "candidate_added=EXTRA001" in response["Location"]
    assert "EXTRA001" in _pool_codes(student)


def test_enroll_without_a_pool_does_not_create_one(client):
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)

    assert _enroll_json(client, "GEAI1001").status_code == 200

    assert not CandidatePoolRecord.objects.filter(student=student).exists()
