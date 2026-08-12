"""P22 — a 學程 must never set the 應修畢業門檻.

``graduation_credit_threshold`` took the maximum ``total_required_credits``
across every joined identity. Joining a 學程 needs no 主修, and a seeded
學程 carries 9 credits, so a program-only student saw 應修畢業門檻 9 學分
on the home page, dashboard, planner and feasibility summary, the F10
total-credit gate passed trivially and the feasibility page declared them
able to graduate.

Only the degree-granting identity types (主修 / 雙主修) set the bar. With
none joined there is no honest number to show, so the threshold is 0 and
every page renders the 尚未設定 state instead.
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
    RequirementRuleRecord,
    StudentIdentityRecord,
)
from apps.graduation.services import (
    graduation_credit_threshold,
    student_credit_totals,
)

pytestmark = pytest.mark.django_db

_PROGRAM_CREDITS = 9


def _requirement(
    identity_type: str,
    *,
    code: str,
    name: str,
    total: int,
    prefix: str,
    min_credits: int,
) -> GraduationRequirementRecord:
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=identity_type, code=code, name=name,
        academic_year=113, total_required_credits=total,
    )
    RequirementRuleRecord.objects.create(
        requirement=requirement, name=f"{name} 必修",
        code_prefix=prefix, min_credits=min_credits,
    )
    return requirement


def _program() -> GraduationRequirementRecord:
    return _requirement(
        GraduationRequirementRecord.IdentityType.PROGRAM,
        code="AI-PROG-113", name="人工智慧學程",
        total=_PROGRAM_CREDITS, prefix="AIP", min_credits=_PROGRAM_CREDITS,
    )


def _student(student_id: str = "p22a", *, completed_credits: int = 3) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id=student_id, name="學程學生", department="CSIE", grade=4,
    )
    course = CourseRecord.objects.create(
        code=f"AIP{student_id}", name="機器學習", credits=completed_credits,
        category="elective", timeslots=[],
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        credits_earned=completed_credits,
    )
    return student


def _login(client: Client, student: StudentRecord) -> None:
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)


def test_program_only_student_has_no_graduation_threshold() -> None:
    student = _student()
    StudentIdentityRecord.objects.create(student=student, requirement=_program())

    assert graduation_credit_threshold(student) == 0
    assert student_credit_totals(student) == (3, 0)


def test_minor_only_student_has_no_graduation_threshold() -> None:
    # A 輔系 is an add-on too: its 20-credit total is not a graduation bar.
    student = _student("p22minor")
    StudentIdentityRecord.objects.create(
        student=student,
        requirement=_requirement(
            GraduationRequirementRecord.IdentityType.MINOR,
            code="MATH-MINOR", name="數學輔系",
            total=20, prefix="MATH", min_credits=20,
        ),
    )

    assert graduation_credit_threshold(student) == 0


def test_major_still_sets_the_threshold_alongside_a_program() -> None:
    student = _student("p22major")
    StudentIdentityRecord.objects.create(student=student, requirement=_program())
    StudentIdentityRecord.objects.create(
        student=student,
        requirement=_requirement(
            GraduationRequirementRecord.IdentityType.MAJOR,
            code="SU47-U1-115", name="資訊工程學系（115）",
            total=128, prefix="CSU", min_credits=15,
        ),
    )

    assert graduation_credit_threshold(student) == 128


def test_double_major_sets_the_threshold() -> None:
    student = _student("p22dm")
    StudentIdentityRecord.objects.create(
        student=student,
        requirement=_requirement(
            GraduationRequirementRecord.IdentityType.DOUBLE_MAJOR,
            code="SU10-U2-115", name="教育學系雙主修（115）",
            total=140, prefix="EDU", min_credits=40,
        ),
    )

    assert graduation_credit_threshold(student) == 140


def test_joining_a_program_through_the_real_flow_sets_no_threshold(client) -> None:
    # The verifier's path: a student with no major joins a 學程 from the
    # 學程推薦 page and the dashboard then advertises 應修畢業門檻 9 學分.
    program = _program()
    student = _student("p22flow")
    _login(client, student)

    response = client.post(
        reverse("graduation:programs"), {"program_code": program.code},
    )
    assert response.status_code == 302

    context = client.get(reverse("graduation:dashboard")).context
    assert context["total_required_credits"] == 0

    content = client.get(reverse("graduation:dashboard")).content.decode()
    assert "應修畢業門檻" not in content


def test_feasibility_does_not_declare_graduation_without_a_threshold(client) -> None:
    student = _student("p22feas")
    StudentIdentityRecord.objects.create(student=student, requirement=_program())
    _login(client, student)

    summary = client.get(reverse("graduation:feasibility")).context[
        "feasibility_summary"
    ]

    assert summary["threshold_missing"] is True
    assert summary["feasible"] is False
    assert summary["total_required_credits"] == 0
    assert "尚無法判定" in summary["status_title"]
    # The vacuous 100% ring the 0 denominator produced is gone too.
    assert summary["completion_percent"] == 0.0


def test_feasibility_keeps_a_real_verdict_once_a_major_exists(client) -> None:
    student = _student("p22feasmajor")
    StudentIdentityRecord.objects.create(
        student=student,
        requirement=_requirement(
            GraduationRequirementRecord.IdentityType.MAJOR,
            code="SU47-U1-116", name="資訊工程學系（116）",
            total=128, prefix="CSU", min_credits=15,
        ),
    )
    _login(client, student)

    summary = client.get(reverse("graduation:feasibility")).context[
        "feasibility_summary"
    ]

    assert summary["threshold_missing"] is False
    assert summary["total_required_credits"] == 128
