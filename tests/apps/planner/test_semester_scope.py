"""P18 — the active-schedule set must be scoped to the current term.

Four helpers used to ask for PLANNED/ENROLLED rows with no semester
clause, so a row left behind by a term that finished months ago still
counted as "on this term's schedule". That produced three user-visible
failures, one per section below:

1. EnrollView short-circuited to ``already_enrolled`` on a match from ANY
   semester, so the 當期開課 / 先修 / 容量 gates never ran and no
   current-term row was ever written.
2. A course sharing a day and period with a finished course was rejected
   as 衝堂 (EnrollView and 套用方案 alike).
3. The my-schedules grid, the credit totals and the planner payload mixed
   other semesters into 本學期 while DropView (correctly scoped all along)
   refused to drop them — a dead 移除 button.
"""
from __future__ import annotations

import json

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
from apps.planner.models import TimetableVersionRecord

pytestmark = pytest.mark.django_db

ENROLL_URL = "/planner/enroll/"
DROP_URL = "/planner/drop/"

PAST_SEMESTER = "112-1"


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="週教授", email="scope@example.edu", department="CSIE", title="教授",
    )


def _course(teacher, code, name, timeslots, *, offered=True) -> CourseRecord:
    course = CourseRecord.objects.create(
        code=code, name=name, credits=3, teacher=teacher,
        category="elective", timeslots=timeslots, capacity=40,
    )
    if offered:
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
        student_id="sc001", name="跨學期學生", department="CSIE", grade=3,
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


def _post_json(client: Client, url: str, code: str):
    return client.post(
        url,
        data=json.dumps({"course_code": code}),
        content_type="application/json",
    )


# ---------------------------------------------------------------------------
# 1. EnrollView must not treat a past-term row as "already on the schedule"
# ---------------------------------------------------------------------------


def test_past_term_row_does_not_short_circuit_the_offering_gate(client):
    """A 112-1 pick must not buy a free pass past 本學期未開課."""
    course = _course(
        _teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}], offered=False,
    )
    student = _student_logged_in(client)
    _row(
        student, course, semester=PAST_SEMESTER,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )

    response = _post_json(client, ENROLL_URL, "CSU0018")

    assert response.status_code == 409
    assert response.json()["error"] == "本學期未開課，無法選課"
    assert not StudentCourseEnrollmentRecord.objects.filter(
        student=student, course=course, semester=current_semester.CODE,
    ).exists()


def test_past_term_row_still_writes_a_current_term_enrollment(client):
    """Re-taking a course finished long ago must create THIS term's row."""
    course = _course(_teacher(), "CSU0018", "演算法", [{"day": 1, "period": 3}])
    student = _student_logged_in(client)
    _row(
        student, course, semester=PAST_SEMESTER,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )

    body = _post_json(client, ENROLL_URL, "CSU0018").json()

    assert body["ok"] is True
    assert body.get("already_enrolled") is not True
    assert StudentCourseEnrollmentRecord.objects.filter(
        student=student, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    ).exists()


# ---------------------------------------------------------------------------
# 2. Conflict detection must only look at this term
# ---------------------------------------------------------------------------


def test_a_finished_course_does_not_clash_with_a_new_one(client):
    teacher = _teacher()
    finished = _course(teacher, "CSU0013", "資料結構", [{"day": 1, "period": 3}])
    wanted = _course(teacher, "CSU0018", "演算法", [{"day": 1, "period": 3}])
    student = _student_logged_in(client)
    _row(student, finished, semester=PAST_SEMESTER)

    response = _post_json(client, ENROLL_URL, "CSU0018")

    assert response.status_code == 200, response.json()
    assert StudentCourseEnrollmentRecord.objects.filter(
        student=student, course=wanted, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    ).exists()


def test_apply_version_does_not_clash_with_a_finished_course(client):
    teacher = _teacher()
    finished = _course(teacher, "CSU0013", "資料結構", [{"day": 2, "period": 4}])
    wanted = _course(teacher, "CSU0018", "演算法", [{"day": 2, "period": 4}])
    student = _student_logged_in(client)
    _row(student, finished, semester=PAST_SEMESTER)
    TimetableVersionRecord.objects.create(
        student=student, version_id="v1", course_codes=[wanted.code],
    )

    response = client.post("/planner/v1/apply/")

    assert response.status_code == 302
    assert StudentCourseEnrollmentRecord.objects.filter(
        student=student, course=wanted, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    ).exists()


# ---------------------------------------------------------------------------
# 3. Grid, credit totals, planner payload and DropView must agree
# ---------------------------------------------------------------------------


def test_my_schedules_excludes_other_semesters(client):
    teacher = _teacher()
    now = _course(teacher, "CSU0018", "演算法", [{"day": 1, "period": 3}])
    past = _course(teacher, "CSU0013", "資料結構", [{"day": 2, "period": 4}])
    student = _student_logged_in(client)
    _row(student, now)
    _row(student, past, semester=PAST_SEMESTER)

    response = client.get(reverse("planner:my-schedules"))

    codes = [row["code"] for row in response.context["enrolled_courses"]]
    assert codes == ["CSU0018"]
    assert response.context["stats"]["total_credits"] == 3
    assert (2, 4) not in response.context["grid_cells"]


def test_planner_payload_agrees_with_the_drop_endpoint(client):
    """Anything the grid renders must be droppable — no dead 移除 button."""
    teacher = _teacher()
    past = _course(teacher, "CSU0013", "資料結構", [{"day": 2, "period": 4}])
    student = _student_logged_in(client)
    _row(student, past, semester=PAST_SEMESTER)

    payload = json.loads(
        client.get("/planner/").context["planner_payload"],
    )

    assert payload["enrolled_codes"] == []
    # The drop endpoint has always refused past-term rows; the grid now
    # agrees instead of offering a button that can only fail.
    assert _post_json(client, DROP_URL, "CSU0013").status_code == 409
