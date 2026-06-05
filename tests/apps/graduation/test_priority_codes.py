"""Tests for required_course_codes_for_student — the UC-14 identity-
priority resolver that feeds the enrollment simulator's boost."""
import pytest

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.graduation.models import (
    GraduationRequirementRecord,
    RequirementCourseRecord,
    RequirementRuleRecord,
    StudentIdentityRecord,
)
from apps.graduation.services import required_course_codes_for_student

pytestmark = pytest.mark.django_db


def _course(code: str) -> CourseRecord:
    teacher = TeacherRecord.objects.create(
        name="T", email=f"{code}@ntnu.edu.tw", department="CSIE", title="教授",
    )
    return CourseRecord.objects.create(
        code=code, name=f"課程{code}", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 1, "period": 3}],
    )


def _identity_with_required_course(student, code, *, is_required=True):
    req = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code=f"REQ-{code}", name=f"主修-{code}", academic_year=113,
        total_required_credits=128,
    )
    rule = RequirementRuleRecord.objects.create(
        requirement=req, name="必修", code_prefix=code[:4], min_credits=3,
    )
    RequirementCourseRecord.objects.create(
        rule=rule, course=_course(code), is_required=is_required,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=req)


def test_returns_required_codes_for_joined_identities() -> None:
    student = StudentRecord.objects.create(
        student_id="s001", name="A", department="CSIE", grade=2,
    )
    _identity_with_required_course(student, "CSIE2030")
    codes = required_course_codes_for_student(student)
    assert "CSIE2030" in codes


def test_excludes_non_required_links() -> None:
    student = StudentRecord.objects.create(
        student_id="s002", name="B", department="CSIE", grade=2,
    )
    _identity_with_required_course(student, "CSIE4040", is_required=False)
    codes = required_course_codes_for_student(student)
    assert "CSIE4040" not in codes


def test_unsaved_student_returns_empty() -> None:
    student = StudentRecord(student_id="ghost", name="G", department="CSIE", grade=1)
    assert required_course_codes_for_student(student) == frozenset()


def test_student_without_identity_returns_empty() -> None:
    student = StudentRecord.objects.create(
        student_id="s003", name="C", department="CSIE", grade=2,
    )
    assert required_course_codes_for_student(student) == frozenset()
