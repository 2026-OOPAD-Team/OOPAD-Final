"""修課紀錄 page — manual add / delete of enrollment history rows.

Completed-row edits must resync StudentCreditBucketRecord so the UC-6
dashboard and UC-7 feasibility see the change. PDF import is future
work and deliberately absent.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.graduation.models import (
    GraduationRequirementRecord,
    RequirementRuleRecord,
    StudentCreditBucketRecord,
    StudentIdentityRecord,
)

pytestmark = pytest.mark.django_db

URL = "/planner/records/"


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授", email="records@example.edu", department="CSIE", title="教授",
    )


def _course(code="CSU0001", name="程式設計（一）", credits=3) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=name, credits=credits, teacher=_teacher(),
        category="required", timeslots=[{"day": 1, "period": 3}], capacity=40,
    )


def _student_logged_in(client: Client, student_id="rc001") -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id=student_id, name="紀錄學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def _join_major_with_prefix(student: StudentRecord, prefix="CSU") -> None:
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="CSIE-MAJOR", name="資工主修", academic_year=113,
        total_required_credits=9,
    )
    RequirementRuleRecord.objects.create(
        requirement=requirement, name="系必修", code_prefix=prefix, min_credits=9,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)


def test_anonymous_gets_login_card(client):
    response = client.get(URL)
    assert response.status_code == 200
    assert "請先登入" in response.content.decode()


def test_anonymous_post_redirects_to_login(client):
    response = client.post(URL, {"semester": "113-1", "course_code": "X"})
    assert response.status_code == 302
    assert "/login/" in response["Location"]


def test_add_completed_record_and_resync_buckets(client):
    course = _course()
    student = _student_logged_in(client)
    _join_major_with_prefix(student)

    response = client.post(URL, {
        "semester": "113-1", "course_code": "csu0001", "status": "completed",
    })
    assert response.status_code == 302
    assert "saved=" in response["Location"]

    record = StudentCourseEnrollmentRecord.objects.get(student=student)
    assert record.course == course
    assert record.status == StudentCourseEnrollmentRecord.Status.COMPLETED
    assert record.credits_earned == 3
    bucket = StudentCreditBucketRecord.objects.get(student=student)
    assert bucket.code_prefix == "CSU"
    assert bucket.earned_credits == 3


def test_same_course_semester_updates_instead_of_duplicating(client):
    _course()
    student = _student_logged_in(client)
    client.post(URL, {"semester": "113-1", "course_code": "CSU0001", "status": "planned"})
    client.post(URL, {"semester": "113-1", "course_code": "CSU0001", "status": "completed"})
    rows = StudentCourseEnrollmentRecord.objects.filter(student=student)
    assert rows.count() == 1
    assert rows.first().status == StudentCourseEnrollmentRecord.Status.COMPLETED


def test_invalid_semester_format_rejected(client):
    _course()
    _student_logged_in(client)
    response = client.post(URL, {
        "semester": "2026 春", "course_code": "CSU0001", "status": "completed",
    })
    assert "error=" in response["Location"]
    assert StudentCourseEnrollmentRecord.objects.count() == 0


def test_non_ascii_digit_semester_rejected(client):
    """``\\d`` is Unicode-aware, so ``１１３-1`` passed the format check and
    stored a transcript row that never compares equal to ``113-1`` — the
    credit buckets and the current-term guards silently skip it."""
    _course()
    _student_logged_in(client)
    for value in ("１１３-1", "١١٣-1", "113-１"):
        response = client.post(URL, {
            "semester": value, "course_code": "CSU0001", "status": "completed",
        })
        assert "error=" in response["Location"], value
    assert StudentCourseEnrollmentRecord.objects.count() == 0


def test_unknown_course_rejected(client):
    _student_logged_in(client)
    response = client.post(URL, {
        "semester": "113-1", "course_code": "NOSUCH", "status": "completed",
    })
    assert "error=" in response["Location"]


def test_delete_own_record_resyncs_buckets(client):
    course = _course()
    student = _student_logged_in(client)
    _join_major_with_prefix(student)
    record = StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester="113-1",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        credits_earned=3,
    )
    StudentCreditBucketRecord.objects.create(
        student=student, code_prefix="CSU", earned_credits=3,
    )
    response = client.post(URL, {"action": "delete", "record_id": record.pk})
    assert "saved=" in response["Location"]
    assert StudentCourseEnrollmentRecord.objects.count() == 0
    assert StudentCreditBucketRecord.objects.count() == 0


def test_cannot_delete_another_students_record(client):
    course = _course()
    other = StudentRecord.objects.create(
        student_id="rc999", name="別人", department="CSIE", grade=2,
    )
    foreign = StudentCourseEnrollmentRecord.objects.create(
        student=other, course=course, semester="113-1",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
    )
    _student_logged_in(client)
    response = client.post(URL, {"action": "delete", "record_id": foreign.pk})
    assert "error=" in response["Location"]
    assert StudentCourseEnrollmentRecord.objects.filter(pk=foreign.pk).exists()


def test_page_lists_rows_with_status_labels(client):
    course = _course()
    student = _student_logged_in(client)
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester="113-1",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
    )
    content = client.get(URL).content.decode()
    assert "程式設計（一）" in content
    assert "已完成" in content
    assert "刪除" in content
