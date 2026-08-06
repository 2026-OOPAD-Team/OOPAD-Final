"""P21 — the 學程推薦 page must show the canonical 已修/應修總學分.

``_build_student_summary`` summed ``identity_progress`` instead of reading
the F31 canonical ``student_credit_totals``:

* 已修 was Σ of every identity's bucket-capped earned credits. F32
  per-identity attribution deliberately writes a course designated by
  two identities into BOTH buckets, so the sum double counts it.
* 應修 was Σ of every identity's rule minimums, not the graduation
  threshold — wrong even for a single-major student.

A verifier reproduced one student reading 12 / 128 on the dashboard and
21 / 78 on the programs page at the same time.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
)
from apps.graduation.models import (
    GraduationRequirementRecord,
    RequirementCourseRecord,
    RequirementRuleRecord,
    StudentIdentityRecord,
)
from apps.graduation.services import (
    program_bucket_key,
    sync_credit_buckets_from_completions,
)

pytestmark = pytest.mark.django_db

_GRADUATION_MINIMUM = 128
_PROGRAM_CODE = "AI-PROG-113"


def _course(code: str, name: str, credits: int) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=name, credits=credits, category="elective", timeslots=[],
    )


def _login(client: Client, student: StudentRecord) -> None:
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)


def _shared_course_student() -> StudentRecord:
    """主修 + 學程 sharing one course, so the identity sums double count it.

    Buckets after the sync: CSU=9 (系必修), CSC=3 (系選修), CSC#AI-PROG-113=3
    (學程) — the single 3-credit CSC0001 lands in two buckets by design.
    Canonical totals are therefore 12 已修 against the 128 threshold, while
    the identity sums read 15 / 78.
    """
    major = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-115", name="資訊工程學系（115）",
        academic_year=115, total_required_credits=_GRADUATION_MINIMUM,
    )
    required_rule = RequirementRuleRecord.objects.create(
        requirement=major, name="系必修課程", code_prefix="CSU", min_credits=15,
    )
    elective_rule = RequirementRuleRecord.objects.create(
        requirement=major, name="系選修課程", code_prefix="CSC", min_credits=54,
    )
    program = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
        code=_PROGRAM_CODE, name="人工智慧學程",
        academic_year=113, total_required_credits=9,
    )
    program_rule = RequirementRuleRecord.objects.create(
        requirement=program, name="AI 核心課程",
        code_prefix=program_bucket_key("CSC", _PROGRAM_CODE), min_credits=9,
    )

    student = StudentRecord.objects.create(
        student_id="p21a", name="雙桶學生", department="CSIE", grade=4,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=major)
    StudentIdentityRecord.objects.create(student=student, requirement=program)

    core = _course("CSU0001", "程式設計（一）", 9)
    shared = _course("CSC0001", "機器學習", 3)
    RequirementCourseRecord.objects.create(
        rule=required_rule, course=core, is_required=True,
    )
    RequirementCourseRecord.objects.create(
        rule=elective_rule, course=shared, is_required=False,
    )
    RequirementCourseRecord.objects.create(
        rule=program_rule, course=shared, is_required=True,
    )
    for course in (core, shared):
        StudentCourseEnrollmentRecord.objects.create(
            student=student, course=course, semester="113-2",
            status=StudentCourseEnrollmentRecord.Status.COMPLETED,
            credits_earned=course.credits,
        )
    sync_credit_buckets_from_completions(student)
    return student


def _single_major_student() -> StudentRecord:
    """One 主修 only: Σ rule minimums (69) is still not the threshold (128)."""
    major = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-114", name="資訊工程學系（114）",
        academic_year=114, total_required_credits=_GRADUATION_MINIMUM,
    )
    RequirementRuleRecord.objects.create(
        requirement=major, name="系必修課程", code_prefix="CSU", min_credits=15,
    )
    RequirementRuleRecord.objects.create(
        requirement=major, name="系選修課程", code_prefix="CSC", min_credits=54,
    )
    student = StudentRecord.objects.create(
        student_id="p21b", name="單主修學生", department="CSIE", grade=4,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=major)
    course = _course("CSU0002", "資料結構", 9)
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED, credits_earned=9,
    )
    sync_credit_buckets_from_completions(student)
    return student


def _summary(client: Client) -> dict:
    response = client.get(reverse("graduation:programs"))
    assert response.status_code == 200
    return response.context["student_summary"]


def _dashboard_totals(client: Client) -> tuple[int, int]:
    context = client.get(reverse("graduation:dashboard")).context
    return context["total_completed_credits"], context["total_required_credits"]


def test_programs_summary_agrees_with_the_dashboard(client) -> None:
    student = _shared_course_student()
    _login(client, student)

    summary = _summary(client)

    assert (summary["earned_credits"], summary["required_credits"]) == (
        _dashboard_totals(client)
    )


def test_programs_summary_does_not_double_count_a_shared_course(client) -> None:
    student = _shared_course_student()
    _login(client, student)

    summary = _summary(client)

    # 9 + 3, the shared CSC0001 counted once — not the 15 the bucket sums give.
    assert summary["earned_credits"] == 12
    assert summary["required_credits"] == _GRADUATION_MINIMUM


def test_programs_denominator_is_the_threshold_for_a_single_major(client) -> None:
    # Not limited to multi-identity students: Σ rule minimums is 69 here.
    student = _single_major_student()
    _login(client, student)

    summary = _summary(client)

    assert summary["required_credits"] == _GRADUATION_MINIMUM
    assert summary["earned_credits"] == 9


def test_programs_page_renders_the_canonical_pair(client) -> None:
    student = _shared_course_student()
    _login(client, student)

    content = client.get(reverse("graduation:programs")).content.decode()

    assert "12 " in content
    assert str(_GRADUATION_MINIMUM) in content
    # The pre-fix identity sums must not reach the page.
    assert "/ 78" not in content
