"""F16 eligibility gates on EnrollView.

Before writing an ENROLLED record, 直接選課 must clear three automatic
gates in addition to the pre-existing timeslot-conflict check:

1. 當期開課 (offered this term) — a CourseOffering must exist for the
   current semester.
2. 先修 (prerequisites) — every prereq_code must be a COMPLETED course.
3. 容量 (capacity) — current-term ENROLLED headcount must be below the
   course capacity when capacity is positive.

add_rule (限修條件, free text) is deliberately NOT auto-enforced; it can
mix prereq lines with unrelated human-readable rules that cannot be
reliably machine-checked, so it stays informational only.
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

pytestmark = pytest.mark.django_db

ENROLL_URL = "/planner/enroll/"


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授", email="gate@example.edu", department="CSIE", title="教授",
    )


def _course(
    teacher,
    code,
    name,
    *,
    timeslots=None,
    capacity=40,
    prereq_codes=None,
) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code,
        name=name,
        credits=3,
        teacher=teacher,
        category="elective",
        timeslots=timeslots if timeslots is not None else [{"day": 1, "period": 3}],
        capacity=capacity,
        prereq_codes=prereq_codes or [],
    )


def _offer(course, *, year=None, term=None) -> CourseOffering:
    return CourseOffering.objects.create(
        school=course.school,
        year=year if year is not None else current_semester.YEAR,
        term=term if term is not None else current_semester.TERM,
        serial_number=course.code,
        course_code=course.code,
        name=course.name,
        credits=course.credits,
        category=course.category,
    )


def _student_logged_in(client: Client, sid: str = "gate01") -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id=sid, name="選課學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def _complete(student, course) -> None:
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester="113-1",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
    )


def _post(client: Client, code: str):
    return client.post(
        ENROLL_URL,
        data=json.dumps({"course_code": code}),
        content_type="application/json",
    )


# --- Gate 1: offered this term ------------------------------------------


def test_blocks_when_not_offered_this_term(client):
    _course(_teacher(), "CSU0018", "演算法")
    _student_logged_in(client)
    response = _post(client, "CSU0018")
    assert response.status_code == 409
    assert "本學期未開課" in response.json()["error"]
    assert StudentCourseEnrollmentRecord.objects.count() == 0


def test_allows_when_offered_this_term(client):
    course = _course(_teacher(), "CSU0018", "演算法")
    _offer(course)
    _student_logged_in(client)
    response = _post(client, "CSU0018")
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert StudentCourseEnrollmentRecord.objects.count() == 1


def test_offering_in_other_term_does_not_count(client):
    course = _course(_teacher(), "CSU0018", "演算法")
    # Same year, previous term — not the current semester.
    _offer(course, year=current_semester.YEAR, term=1 if current_semester.TERM != 1 else 2)
    _student_logged_in(client)
    response = _post(client, "CSU0018")
    assert response.status_code == 409
    assert "本學期未開課" in response.json()["error"]
    assert StudentCourseEnrollmentRecord.objects.count() == 0


# --- Gate 2: prerequisites ----------------------------------------------


def test_blocks_when_prereq_not_completed(client):
    teacher = _teacher()
    _course(teacher, "CSU0001", "計算機概論")
    target = _course(teacher, "CSU0013", "資料結構", prereq_codes=["CSU0001"])
    _offer(target)
    _student_logged_in(client)
    response = _post(client, "CSU0013")
    assert response.status_code == 409
    assert "CSU0001" in response.json()["error"]
    assert StudentCourseEnrollmentRecord.objects.count() == 0


def test_allows_when_prereq_completed(client):
    teacher = _teacher()
    pre = _course(teacher, "CSU0001", "計算機概論")
    target = _course(teacher, "CSU0013", "資料結構", prereq_codes=["CSU0001"])
    _offer(target)
    student = _student_logged_in(client)
    _complete(student, pre)
    response = _post(client, "CSU0013")
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_partial_prereq_completion_lists_only_missing(client):
    teacher = _teacher()
    pre1 = _course(teacher, "CSU0001", "計算機概論")
    _course(teacher, "CSU0002", "離散數學")
    target = _course(
        teacher, "CSU0013", "資料結構", prereq_codes=["CSU0001", "CSU0002"],
    )
    _offer(target)
    student = _student_logged_in(client)
    _complete(student, pre1)  # CSU0001 done, CSU0002 still missing
    response = _post(client, "CSU0013")
    assert response.status_code == 409
    error = response.json()["error"]
    assert "CSU0002" in error
    assert "CSU0001" not in error


def test_planned_prereq_does_not_satisfy_gate(client):
    teacher = _teacher()
    # Distinct timeslot so the PLANNED prereq does not trip the conflict
    # gate — we want to reach the prereq gate specifically.
    pre = _course(teacher, "CSU0001", "計算機概論", timeslots=[{"day": 4, "period": 2}])
    target = _course(teacher, "CSU0013", "資料結構", prereq_codes=["CSU0001"])
    _offer(target)
    student = _student_logged_in(client)
    # A merely PLANNED prereq is not yet COMPLETED, so the gate holds.
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=pre, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )
    response = _post(client, "CSU0013")
    assert response.status_code == 409
    assert "CSU0001" in response.json()["error"]


# --- Gate 3: capacity ----------------------------------------------------


def _other_enrolled(course, n: int) -> None:
    for i in range(n):
        other = StudentRecord.objects.create(
            student_id=f"cap{i:03d}", name="別的學生", department="CSIE", grade=2,
        )
        StudentCourseEnrollmentRecord.objects.create(
            student=other, course=course, semester=current_semester.CODE,
            status=StudentCourseEnrollmentRecord.Status.ENROLLED,
        )


def test_blocks_when_capacity_full(client):
    course = _course(_teacher(), "CSU0018", "演算法", capacity=1)
    _offer(course)
    _other_enrolled(course, 1)  # exactly at capacity
    _student_logged_in(client, sid="gate01")
    response = _post(client, "CSU0018")
    assert response.status_code == 409
    assert "名額已滿" in response.json()["error"]
    # Only the pre-existing other enrollment remains; ours was blocked.
    assert StudentCourseEnrollmentRecord.objects.filter(course=course).count() == 1


def test_allows_when_one_seat_left(client):
    course = _course(_teacher(), "CSU0018", "演算法", capacity=2)
    _offer(course)
    _other_enrolled(course, 1)  # one seat short of full
    _student_logged_in(client, sid="gate01")
    response = _post(client, "CSU0018")
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert StudentCourseEnrollmentRecord.objects.filter(course=course).count() == 2


def test_capacity_zero_means_unlimited(client):
    course = _course(_teacher(), "CSU0018", "演算法", capacity=0)
    _offer(course)
    _other_enrolled(course, 5)
    _student_logged_in(client, sid="gate01")
    response = _post(client, "CSU0018")
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_capacity_ignores_other_semester_and_planned(client):
    course = _course(_teacher(), "CSU0018", "演算法", capacity=1)
    _offer(course)
    # A PLANNED current-term row and an ENROLLED row from another term
    # must NOT consume the single seat.
    planned = StudentRecord.objects.create(
        student_id="capP", name="計畫學生", department="CSIE", grade=2,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=planned, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )
    past = StudentRecord.objects.create(
        student_id="capO", name="過往學生", department="CSIE", grade=2,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=past, course=course, semester="113-1",
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    _student_logged_in(client, sid="gate01")
    response = _post(client, "CSU0018")
    assert response.status_code == 200
    assert response.json()["ok"] is True


# --- Idempotency must survive the new gates ------------------------------


def test_idempotent_reenroll_not_blocked_by_gates(client):
    """A course already on the schedule re-adds as a no-op success even
    when it would now fail the offering / prereq / capacity gates."""
    course = _course(
        _teacher(), "CSU0018", "演算法", capacity=1, prereq_codes=["NOPE"],
    )
    # No offering, missing prereq, at capacity — every gate would block a
    # fresh enroll.
    student = _student_logged_in(client)
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    response = _post(client, "CSU0018")
    assert response.status_code == 200
    assert response.json()["already_enrolled"] is True
    assert StudentCourseEnrollmentRecord.objects.filter(course=course).count() == 1


# --- Form flow surfaces gate errors via banner param ---------------------


def test_form_post_blocked_gate_redirects_with_error_param(client):
    _course(_teacher(), "CSU0018", "演算法")  # not offered this term
    _student_logged_in(client)
    response = client.post(
        ENROLL_URL,
        {"course_code": "CSU0018", "next": reverse("planner:batch-add")},
    )
    assert response.status_code == 302
    assert "enroll_error=" in response["Location"]
    assert StudentCourseEnrollmentRecord.objects.count() == 0


# --- Re-enrolling a previously DROPPED course must not silently no-op -----


def test_reenroll_after_drop_actually_enrolls(client):
    """Re-選課 a course that was DROPPED this term must flip the existing
    row to ENROLLED. The (student, course, semester) unique key means the
    old get_or_create found the DROPPED row and returned it unchanged while
    the view still answered ok:true — a silent false success. The row must
    end up ENROLLED, matching the reported ok:true."""
    course = _course(_teacher(), "CSU0018", "演算法")
    _offer(course)
    student = _student_logged_in(client)
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.DROPPED,
    )
    response = _post(client, "CSU0018")
    assert response.status_code == 200
    assert response.json()["ok"] is True
    row = StudentCourseEnrollmentRecord.objects.get(
        student=student, course=course, semester=current_semester.CODE,
    )
    assert row.status == StudentCourseEnrollmentRecord.Status.ENROLLED
    # Exactly one row — no duplicate created alongside the DROPPED one.
    assert StudentCourseEnrollmentRecord.objects.filter(
        student=student, course=course,
    ).count() == 1


# --- RecordsView must not be a bypass around the F16 gates ----------------

RECORDS_URL = "/planner/records/"


def test_records_cannot_mint_current_term_enrolled(client):
    """RecordsView (manual transcript editor) is a fourth write path into
    StudentCourseEnrollmentRecord. It must not create a current-term
    ENROLLED row for a course that never cleared the enrollment gates
    (here: not offered this term). Current-term ENROLLED is minted only
    through the gated 選課 flow."""
    _course(_teacher(), "CSU0018", "演算法")  # not offered this term
    _student_logged_in(client)
    response = client.post(RECORDS_URL, {
        "action": "add",
        "semester": current_semester.CODE,
        "course_code": "CSU0018",
        "status": StudentCourseEnrollmentRecord.Status.ENROLLED,
    })
    assert response.status_code == 302
    assert "error=" in response["Location"]
    assert StudentCourseEnrollmentRecord.objects.filter(
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    ).count() == 0


def test_records_still_accepts_past_completed_record(client):
    """The bypass fix must not break RecordsView's real job: recording a
    past-semester COMPLETED course stays allowed."""
    _course(_teacher(), "CSU0001", "計算機概論")
    _student_logged_in(client)
    response = client.post(RECORDS_URL, {
        "action": "add",
        "semester": "113-1",
        "course_code": "CSU0001",
        "status": StudentCourseEnrollmentRecord.Status.COMPLETED,
    })
    assert response.status_code == 302
    assert "saved=" in response["Location"]
    assert StudentCourseEnrollmentRecord.objects.filter(
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        semester="113-1",
    ).count() == 1
