"""直接選課 — EnrollView adds a course to this term's schedule.

加入候補 (candidate pool) stays the compare flow; this endpoint is the
direct path onto the 已選課程清單.
"""
from __future__ import annotations

import json
from urllib.parse import parse_qsl, urlsplit

import pytest
from django.contrib.auth.models import User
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

pytestmark = pytest.mark.django_db

ENROLL_URL = "/planner/enroll/"


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授", email="enroll@example.edu", department="CSIE", title="教授",
    )


def _course(teacher, code, name, timeslots, *, offered=True) -> CourseRecord:
    course = CourseRecord.objects.create(
        code=code, name=name, credits=3, teacher=teacher,
        category="elective", timeslots=timeslots, capacity=40,
    )
    if offered:
        # F16 offered-this-term gate: a direct 選課 now requires a current
        # -semester CourseOffering. These tests exercise the other paths
        # (conflict / idempotency / redirects), so give every course a
        # current-term offering unless a test opts out.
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
        student_id="en001", name="選課學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def _post_json(client: Client, code: str):
    return client.post(
        ENROLL_URL,
        data=json.dumps({"course_code": code}),
        content_type="application/json",
    )


def test_anonymous_json_post_403(client):
    _course(_teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}])
    response = _post_json(client, "CSU0018")
    assert response.status_code == 403
    assert StudentCourseEnrollmentRecord.objects.count() == 0


def test_anonymous_form_post_redirects_to_login(client):
    _course(_teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}])
    response = client.post(ENROLL_URL, {"course_code": "CSU0018"})
    assert response.status_code == 302
    assert "/login/" in response["Location"]


def test_enroll_creates_current_semester_record(client):
    _course(_teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}])
    student = _student_logged_in(client)
    response = _post_json(client, "CSU0018")
    assert response.status_code == 200
    assert response.json()["ok"] is True
    record = StudentCourseEnrollmentRecord.objects.get(student=student)
    assert record.course.code == "CSU0018"
    assert record.semester == current_semester.CODE
    assert record.status == StudentCourseEnrollmentRecord.Status.ENROLLED


def test_enroll_is_idempotent_for_active_courses(client):
    # "Active" means active THIS term (P18). The row used to sit in
    # ``114-1`` and still short-circuit here, which is precisely the bug:
    # a past-term pick bought a free pass past the F16 gates. The
    # cross-term case now has its own coverage in test_semester_scope.py.
    teacher = _teacher()
    course = _course(teacher, "CSU0018", "演算法", [{"day": 1, "period": 3}])
    student = _student_logged_in(client)
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    response = _post_json(client, "CSU0018")
    assert response.status_code == 200
    assert response.json()["already_enrolled"] is True
    assert StudentCourseEnrollmentRecord.objects.count() == 1


def test_enroll_upgrades_existing_current_term_planned_to_enrolled(client):
    """F07-3: 直接選課 on a course the student already has PLANNED for the
    current term upgrades that row to ENROLLED (planned→enrolled), rather
    than returning success while leaving the row PLANNED."""
    course = _course(_teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}])
    student = _student_logged_in(client)
    planned = StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )
    response = _post_json(client, "CSU0018")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    # A real transition happened — not the idempotent already_enrolled no-op.
    assert "already_enrolled" not in body

    planned.refresh_from_db()
    assert planned.status == StudentCourseEnrollmentRecord.Status.ENROLLED
    # Upgraded in place — still exactly one row for this (student, course).
    assert StudentCourseEnrollmentRecord.objects.filter(
        student=student, course=course,
    ).count() == 1


def test_enroll_rejects_timeslot_conflict(client):
    teacher = _teacher()
    occupied = _course(teacher, "CSU0013", "資料結構", [{"day": 2, "period": 3}])
    _course(teacher, "CSU0018", "演算法", [{"day": 2, "period": 3}])
    student = _student_logged_in(client)
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=occupied, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    response = _post_json(client, "CSU0018")
    assert response.status_code == 409
    assert "衝堂" in response.json()["error"]
    assert "資料結構" in response.json()["error"]
    assert StudentCourseEnrollmentRecord.objects.count() == 1


def test_enroll_unknown_code_400(client):
    _student_logged_in(client)
    response = _post_json(client, "NOSUCH")
    assert response.status_code == 400


def test_form_post_redirects_back_with_banner_param(client):
    _course(_teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}])
    _student_logged_in(client)
    response = client.post(
        ENROLL_URL,
        {"course_code": "CSU0018", "next": reverse("planner:batch-add")},
    )
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("planner:batch-add"))
    assert "enrolled=CSU0018" in response["Location"]


def test_form_post_conflict_redirects_with_error_param(client):
    teacher = _teacher()
    occupied = _course(teacher, "CSU0013", "資料結構", [{"day": 2, "period": 3}])
    _course(teacher, "CSU0018", "演算法", [{"day": 2, "period": 3}])
    student = _student_logged_in(client)
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=occupied, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    response = client.post(ENROLL_URL, {"course_code": "CSU0018"})
    assert response.status_code == 302
    assert "enroll_error=" in response["Location"]


def test_form_post_with_query_bearing_next_keeps_page_param(client):
    """next=/planner/batch-add/?page=2 must stay on page 2, one '?' only."""
    _course(_teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}])
    _student_logged_in(client)
    response = client.post(
        ENROLL_URL,
        {
            "course_code": "CSU0018",
            "next": f"{reverse('planner:batch-add')}?page=2",
        },
    )
    assert response.status_code == 302
    location = response["Location"]
    assert location.count("?") == 1
    query = dict(parse_qsl(urlsplit(location).query))
    assert query["page"] == "2"
    assert query["enrolled"] == "CSU0018"


def test_form_post_error_with_query_bearing_next_is_well_formed(client):
    teacher = _teacher()
    occupied = _course(teacher, "CSU0013", "資料結構", [{"day": 2, "period": 3}])
    _course(teacher, "CSU0018", "演算法", [{"day": 2, "period": 3}])
    student = _student_logged_in(client)
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=occupied, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    response = client.post(
        ENROLL_URL,
        {
            "course_code": "CSU0018",
            "next": f"{reverse('planner:batch-add')}?page=2",
        },
    )
    assert response.status_code == 302
    location = response["Location"]
    assert location.count("?") == 1
    query = dict(parse_qsl(urlsplit(location).query))
    assert query["page"] == "2"
    assert "衝堂" in query["enroll_error"]
