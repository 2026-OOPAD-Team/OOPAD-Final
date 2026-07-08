"""課程架構 links drive credit classification (link-first, prefix-fallback).

Pre-fix, bucketing was longest-prefix only: a CSU-coded elective listed
under the CSC-prefixed 系選修 rule (e.g. 作業系統 CSU0033) accrued into
the 系必修 bucket. Course links from the imported 課程架構 now win.
"""
from __future__ import annotations

import pytest

from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
)
from apps.graduation.models import (
    GraduationRequirementRecord,
    RequirementCourseRecord,
    RequirementRuleRecord,
    StudentCreditBucketRecord,
    StudentIdentityRecord,
)
from apps.graduation.services import (
    build_graduation_plan,
    load_student_bucket_overrides,
    sync_credit_buckets_from_completions,
)

pytestmark = pytest.mark.django_db


def _structure_with_linked_elective() -> tuple[StudentRecord, CourseRecord]:
    """CSIE-like structure: CSU 必修 rule + CSC 選修 rule that links a
    CSU-coded elective (the real 課架 shape that broke prefix-only)."""
    required_course = CourseRecord.objects.create(
        code="CSU0001", name="程式設計（一）", credits=3,
        category="required", timeslots=[],
    )
    elective_course = CourseRecord.objects.create(
        code="CSU0033", name="作業系統", credits=3,
        category="elective", timeslots=[],
    )
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-115", name="資訊工程學系課程架構(115)",
        academic_year=115, total_required_credits=128,
    )
    required_rule = RequirementRuleRecord.objects.create(
        requirement=requirement, name="系必修課程",
        code_prefix="CSU", min_credits=15,
    )
    elective_rule = RequirementRuleRecord.objects.create(
        requirement=requirement, name="系選修課程",
        code_prefix="CSC", min_credits=54,
    )
    RequirementCourseRecord.objects.create(
        rule=required_rule, course=required_course, is_required=True,
    )
    RequirementCourseRecord.objects.create(
        rule=elective_rule, course=elective_course, is_required=False,
    )
    student = StudentRecord.objects.create(
        student_id="la001", name="連結學生", department="CSIE", grade=2,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)
    return student, elective_course


def test_overrides_map_linked_courses_to_their_rule_prefix():
    student, _ = _structure_with_linked_elective()
    overrides = load_student_bucket_overrides(student)
    # F32: the value is a per-identity tuple of buckets. Here each course is
    # linked by a single identity, so each maps to a length-1 tuple.
    assert overrides["CSU0001"] == ("CSU",)   # required link
    assert overrides["CSU0033"] == ("CSC",)   # elective link beats CSU prefix


def test_bucket_sync_classifies_linked_elective_into_elective_bucket():
    student, elective_course = _structure_with_linked_elective()
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=elective_course, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        credits_earned=3,
    )
    sync_credit_buckets_from_completions(student)
    buckets = {
        b.code_prefix: b.earned_credits
        for b in StudentCreditBucketRecord.objects.filter(student=student)
    }
    # Pre-fix this was {"CSU": 3} — the elective inflated 系必修.
    assert buckets == {"CSC": 3}


def test_unlinked_courses_still_fall_back_to_prefix():
    student, _ = _structure_with_linked_elective()
    unlinked = CourseRecord.objects.create(
        code="CSU0099", name="未連結課程", credits=3,
        category="elective", timeslots=[],
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=unlinked, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        credits_earned=3,
    )
    sync_credit_buckets_from_completions(student)
    buckets = {
        b.code_prefix: b.earned_credits
        for b in StudentCreditBucketRecord.objects.filter(student=student)
    }
    assert buckets == {"CSU": 3}


def test_feasibility_counts_enrolled_courses_as_scheduled():
    student, _ = _structure_with_linked_elective()
    required = CourseRecord.objects.get(code="CSU0001")
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=required, semester="114-2",
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    plan = build_graduation_plan(student, target_semester="116-2")
    # 修課中 must register as scheduled, not as an unplanned risk.
    assert plan.planned_course_semesters.get("CSU0001") == "114-2"
