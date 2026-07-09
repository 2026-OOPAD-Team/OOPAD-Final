"""F05 — apply a saved TimetableVersionRecord onto the real schedule.

POST /planner/<version_id>/apply/ turns a saved 排課方案 into this term's
actual 已選課程 by ENROLLING each of its courses, reusing the exact
EnrollView eligibility gates (當期開課 / 先修 / 容量) and the timeslot
conflict check. It merges into (never clears) the existing schedule:

- eligible, non-conflicting courses become ENROLLED;
- courses already ENROLLED this term are an idempotent skip (no dup);
- courses that clash with the existing schedule (or with an
  earlier-applied course in the same plan) or fail a gate are NOT
  written and are collected into a 未套用 list with a per-course reason;
- courses NOT referenced by the plan are never touched.

Anonymous users are bounced to login, writing nothing.
"""
from __future__ import annotations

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


def _apply_url(version_id: str) -> str:
    return f"/planner/{version_id}/apply/"


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授", email="apply@example.edu", department="CSIE", title="教授",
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


def _student_logged_in(client: Client, sid: str = "apply01") -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id=sid, name="套用學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def _version(student, codes, version_id="v1") -> TimetableVersionRecord:
    return TimetableVersionRecord.objects.create(
        student=student,
        version_id=version_id,
        name="方案 1",
        semester=current_semester.CODE,
        course_codes=codes,
    )


def _enrolled_codes(student) -> set[str]:
    return set(
        StudentCourseEnrollmentRecord.objects.filter(
            student=student,
            semester=current_semester.CODE,
            status=StudentCourseEnrollmentRecord.Status.ENROLLED,
        ).values_list("course__code", flat=True)
    )


# --- Happy path: eligible courses become ENROLLED ------------------------


def test_apply_enrolls_all_eligible_courses(client):
    teacher = _teacher()
    a = _course(teacher, "CSU0001", "計概", timeslots=[{"day": 1, "period": 2}])
    b = _course(teacher, "CSU0002", "離散", timeslots=[{"day": 2, "period": 4}])
    _offer(a)
    _offer(b)
    student = _student_logged_in(client)
    _version(student, ["CSU0001", "CSU0002"])

    response = client.post(_apply_url("v1"))
    assert response.status_code == 302
    assert reverse("planner:my-schedules") in response["Location"]
    assert _enrolled_codes(student) == {"CSU0001", "CSU0002"}

    result = client.session["planner_apply_result"]
    assert set(result["applied"]) == {"CSU0001", "CSU0002"}
    assert result["rejected"] == []


# --- Gate: not offered this term is collected, not written ----------------


def test_apply_skips_course_not_offered(client):
    teacher = _teacher()
    a = _course(teacher, "CSU0001", "計概", timeslots=[{"day": 1, "period": 2}])
    _offer(a)
    # CSU0002 has no offering this term.
    _course(teacher, "CSU0002", "離散", timeslots=[{"day": 2, "period": 4}])
    student = _student_logged_in(client)
    _version(student, ["CSU0001", "CSU0002"])

    client.post(_apply_url("v1"))
    assert _enrolled_codes(student) == {"CSU0001"}

    result = client.session["planner_apply_result"]
    assert result["applied"] == ["CSU0001"]
    rejected_codes = {r["code"] for r in result["rejected"]}
    assert rejected_codes == {"CSU0002"}
    reason = next(r["reason"] for r in result["rejected"] if r["code"] == "CSU0002")
    assert "未開課" in reason


# --- Gate: missing prerequisite ------------------------------------------


def test_apply_skips_missing_prereq(client):
    teacher = _teacher()
    _course(teacher, "CSU0001", "計概", timeslots=[{"day": 1, "period": 2}])
    target = _course(
        teacher, "CSU0013", "資結",
        timeslots=[{"day": 3, "period": 3}], prereq_codes=["CSU0001"],
    )
    _offer(target)
    student = _student_logged_in(client)
    _version(student, ["CSU0013"])

    client.post(_apply_url("v1"))
    assert _enrolled_codes(student) == set()
    result = client.session["planner_apply_result"]
    assert result["applied"] == []
    reason = next(r["reason"] for r in result["rejected"] if r["code"] == "CSU0013")
    assert "CSU0001" in reason


# --- Gate: capacity full -------------------------------------------------


def test_apply_skips_full_capacity(client):
    teacher = _teacher()
    course = _course(
        teacher, "CSU0018", "演算法",
        timeslots=[{"day": 1, "period": 5}], capacity=1,
    )
    _offer(course)
    other = StudentRecord.objects.create(
        student_id="other1", name="別人", department="CSIE", grade=2,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=other, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    student = _student_logged_in(client)
    _version(student, ["CSU0018"])

    client.post(_apply_url("v1"))
    assert _enrolled_codes(student) == set()
    result = client.session["planner_apply_result"]
    reason = next(r["reason"] for r in result["rejected"] if r["code"] == "CSU0018")
    assert "名額已滿" in reason


# --- Conflict with an existing enrolled course ---------------------------


def test_apply_skips_conflict_with_existing_schedule(client):
    teacher = _teacher()
    # Existing enrolled course occupies 週一第3節.
    existing = _course(
        teacher, "EXIST01", "既有課", timeslots=[{"day": 1, "period": 3}],
    )
    _offer(existing)
    # Version course wants the same slot.
    clash = _course(
        teacher, "CSU0002", "衝堂課", timeslots=[{"day": 1, "period": 3}],
    )
    _offer(clash)
    student = _student_logged_in(client)
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=existing, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    _version(student, ["CSU0002"])

    client.post(_apply_url("v1"))
    # The clashing course was NOT written; the existing one is intact.
    assert _enrolled_codes(student) == {"EXIST01"}
    result = client.session["planner_apply_result"]
    reason = next(r["reason"] for r in result["rejected"] if r["code"] == "CSU0002")
    assert "衝堂" in reason


# --- Internal conflict between two courses in the same plan ---------------


def test_apply_reports_internal_conflict(client):
    teacher = _teacher()
    a = _course(teacher, "CSU0001", "甲", timeslots=[{"day": 4, "period": 2}])
    b = _course(teacher, "CSU0002", "乙", timeslots=[{"day": 4, "period": 2}])
    _offer(a)
    _offer(b)
    student = _student_logged_in(client)
    _version(student, ["CSU0001", "CSU0002"])

    client.post(_apply_url("v1"))
    # Exactly one of the two clashing courses gets enrolled; the other is
    # reported as a conflict rather than silently dropped.
    enrolled = _enrolled_codes(student)
    assert enrolled == {"CSU0001"}
    result = client.session["planner_apply_result"]
    assert result["applied"] == ["CSU0001"]
    reason = next(r["reason"] for r in result["rejected"] if r["code"] == "CSU0002")
    assert "衝堂" in reason


# --- Idempotency: already-enrolled course is a no-op skip -----------------


def test_apply_idempotent_for_already_enrolled(client):
    teacher = _teacher()
    course = _course(teacher, "CSU0001", "計概", timeslots=[{"day": 1, "period": 2}])
    _offer(course)
    student = _student_logged_in(client)
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    _version(student, ["CSU0001"])

    client.post(_apply_url("v1"))
    # Still exactly one ENROLLED row, no duplicate, no error.
    assert StudentCourseEnrollmentRecord.objects.filter(
        student=student, course=course,
    ).count() == 1
    result = client.session["planner_apply_result"]
    assert result["rejected"] == []
    assert "CSU0001" in result["already"]


# --- Courses outside the plan stay untouched -----------------------------


def test_apply_does_not_touch_courses_outside_plan(client):
    teacher = _teacher()
    outside = _course(
        teacher, "OUT001", "計畫外", timeslots=[{"day": 5, "period": 1}],
    )
    _offer(outside)
    inside = _course(
        teacher, "CSU0001", "計畫內", timeslots=[{"day": 1, "period": 2}],
    )
    _offer(inside)
    student = _student_logged_in(client)
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=outside, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    _version(student, ["CSU0001"])

    client.post(_apply_url("v1"))
    # Both the pre-existing OUT001 and the newly applied CSU0001 are enrolled.
    assert _enrolled_codes(student) == {"OUT001", "CSU0001"}
    # The outside course row was not duplicated or altered.
    assert StudentCourseEnrollmentRecord.objects.filter(
        student=student, course=outside,
    ).count() == 1


# --- Anonymous users are bounced to login, nothing written ---------------


def test_apply_requires_login(client):
    # No StudentRecord exists, so resolve_authenticated_student returns
    # None (its pytest fallback only fires when a student is present) —
    # the same anonymous contract EnrollView's tests exercise. The auth
    # guard runs before any version lookup, so a missing version is moot.
    teacher = _teacher()
    course = _course(teacher, "CSU0001", "計概")
    _offer(course)

    response = client.post(_apply_url("v1"))
    assert response.status_code == 302
    assert reverse("core:login") in response["Location"]
    assert StudentCourseEnrollmentRecord.objects.count() == 0


# --- Unknown / non-owned version is reported, not applied -----------------


def test_apply_unknown_version_reports_error(client):
    _student_logged_in(client)
    response = client.post(_apply_url("does-not-exist"))
    assert response.status_code == 302
    assert reverse("planner:my-schedules") in response["Location"]
    assert StudentCourseEnrollmentRecord.objects.count() == 0
    result = client.session["planner_apply_result"]
    assert result.get("error")


# --- Banner is rendered on the my-schedules page (non-silent) ------------


def test_apply_result_banner_rendered_on_my_schedules(client):
    teacher = _teacher()
    a = _course(teacher, "CSU0001", "計概", timeslots=[{"day": 1, "period": 2}])
    _offer(a)
    _course(teacher, "CSU0002", "未開課", timeslots=[{"day": 2, "period": 4}])
    student = _student_logged_in(client)
    _version(student, ["CSU0001", "CSU0002"])

    client.post(_apply_url("v1"))
    page = client.get(reverse("planner:my-schedules"))
    body = page.content.decode("utf-8")
    assert "已套用" in body
    assert "未套用" in body
    # The flash is one-shot: a second render no longer shows it.
    assert "planner_apply_result" not in client.session
