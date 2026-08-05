"""退選 — DropView takes a course off this term's schedule.

The React planner's 移除 control used to be pure client state: nothing was
persisted, so the course reappeared on the next reload and kept counting
toward credits, conflict checks and the graduation math. These tests pin
the real transition (the current-term row flips to DROPPED) and the JSON
contract the React grid re-syncs itself from.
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
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)

pytestmark = pytest.mark.django_db

DROP_URL = "/planner/drop/"


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="陳教授", email="drop@example.edu", department="CSIE", title="教授",
    )


def _course(teacher, code, name, timeslots) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=name, credits=3, teacher=teacher,
        category="elective", timeslots=timeslots, capacity=40,
    )


def _student_logged_in(client: Client) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="dr001", name="退選學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def _row(student, course, *, semester=None, status=None):
    return StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course,
        semester=semester or current_semester.CODE,
        status=status or StudentCourseEnrollmentRecord.Status.ENROLLED,
    )


def _post_json(client: Client, code: str):
    return client.post(
        DROP_URL,
        data=json.dumps({"course_code": code}),
        content_type="application/json",
    )


def _planner_enrolled_codes(client: Client) -> list[str]:
    """The codes a fresh planner page boots the React grid with."""
    response = client.get("/planner/")
    assert response.status_code == 200
    return json.loads(response.context["planner_payload"])["enrolled_codes"]


def test_anonymous_json_post_403(client):
    _course(_teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}])
    response = _post_json(client, "CSU0018")
    assert response.status_code == 403


def test_drop_flips_current_term_enrolled_to_dropped(client):
    course = _course(_teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}])
    student = _student_logged_in(client)
    row = _row(student, course)

    response = _post_json(client, "CSU0018")

    assert response.status_code == 200
    assert response.json()["ok"] is True
    row.refresh_from_db()
    assert row.status == StudentCourseEnrollmentRecord.Status.DROPPED


def test_drop_flips_current_term_planned_to_dropped(client):
    course = _course(_teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}])
    student = _student_logged_in(client)
    row = _row(
        student, course,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )

    assert _post_json(client, "CSU0018").status_code == 200

    row.refresh_from_db()
    assert row.status == StudentCourseEnrollmentRecord.Status.DROPPED


def test_dropped_course_is_gone_after_a_reload(client):
    """The whole point: 移除 must survive the next page load."""
    teacher = _teacher()
    dropped = _course(teacher, "CSU0018", "演算法", [{"day": 1, "period": 3}])
    kept = _course(teacher, "CSU0013", "資料結構", [{"day": 2, "period": 3}])
    student = _student_logged_in(client)
    _row(student, dropped)
    _row(student, kept)

    assert _post_json(client, "CSU0018").status_code == 200

    assert _planner_enrolled_codes(client) == ["CSU0013"]


def test_drop_response_carries_the_remaining_enrolled_codes(client):
    """The client updates from the response, so it must ship the new state."""
    teacher = _teacher()
    dropped = _course(teacher, "CSU0018", "演算法", [{"day": 1, "period": 3}])
    kept = _course(teacher, "CSU0013", "資料結構", [{"day": 2, "period": 3}])
    student = _student_logged_in(client)
    _row(student, dropped)
    _row(student, kept)

    body = _post_json(client, "CSU0018").json()

    assert body["course_code"] == "CSU0018"
    assert body["enrolled_codes"] == ["CSU0013"]


def test_drop_leaves_other_semester_rows_alone(client):
    course = _course(_teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}])
    student = _student_logged_in(client)
    past = _row(
        student, course, semester="113-1",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
    )
    current = _row(student, course)

    assert _post_json(client, "CSU0018").status_code == 200

    past.refresh_from_db()
    current.refresh_from_db()
    assert past.status == StudentCourseEnrollmentRecord.Status.COMPLETED
    assert current.status == StudentCourseEnrollmentRecord.Status.DROPPED


def test_drop_is_scoped_to_the_requesting_student(client):
    course = _course(_teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}])
    student = _student_logged_in(client)
    other = StudentRecord.objects.create(
        student_id="dr002", name="別人", department="CSIE", grade=2,
    )
    mine = _row(student, course)
    theirs = _row(other, course)

    assert _post_json(client, "CSU0018").status_code == 200

    mine.refresh_from_db()
    theirs.refresh_from_db()
    assert mine.status == StudentCourseEnrollmentRecord.Status.DROPPED
    assert theirs.status == StudentCourseEnrollmentRecord.Status.ENROLLED


def test_drop_unknown_code_400(client):
    _student_logged_in(client)
    response = _post_json(client, "NOSUCH")
    assert response.status_code == 400
    assert response.json()["ok"] is False


def test_drop_course_not_on_this_term_schedule_reports_an_error(client):
    """Never a silent success — the user must learn nothing was removed."""
    _course(_teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}])
    _student_logged_in(client)

    response = _post_json(client, "CSU0018")

    assert response.status_code == 409
    assert response.json()["ok"] is False
    assert response.json()["error"]


def test_form_post_redirects_back_with_banner_param(client):
    course = _course(_teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}])
    student = _student_logged_in(client)
    _row(student, course)

    response = client.post(
        DROP_URL,
        {"course_code": "CSU0018", "next": f"{reverse('planner:my-schedules')}?tab=1"},
    )

    assert response.status_code == 302
    location = response["Location"]
    assert location.count("?") == 1
    query = dict(parse_qsl(urlsplit(location).query))
    assert query["tab"] == "1"
    assert query["dropped"] == "CSU0018"
