"""F30 學程學分桶隔離 + F32 多身分歸戶確定性.

F30: a 學程 (PROGRAM) rule must not key its credit bucket on a plain
letter prefix (e.g. "CSC") shared with the 系選修 rule, or any 系選修 CSC
credit floods the 學程 progress ring. Program rules get an isolation key
via ``program_bucket_key`` so only courses explicitly linked to the
學程 accrue into it.

F32: ``load_student_bucket_overrides`` must classify a course linked by
several identities deterministically (independent of DB / dict order).
Chosen policy — per-identity attribution: a course counts into EACH
identity that designates it, ordered by identity priority
(主修 > 雙主修 > 輔系 > 學程).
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
    load_student_bucket_overrides,
    load_student_total_completed_credits,
    program_bucket_key,
    student_credit_totals,
    sync_credit_buckets_from_completions,
)

pytestmark = pytest.mark.django_db


_PROGRAM_CODE = "AI-PROGRAM-TEST"
_PROGRAM_KEY = program_bucket_key("CSC", _PROGRAM_CODE)


def _course(code: str, credits: int = 3) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=code, credits=credits, category="elective", timeslots=[],
    )


def _major_plus_program() -> tuple[StudentRecord, dict]:
    """資工 major (系必修 CSU / 系選修 CSC) + AI 學程 keyed on an isolation key."""
    major = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-115", name="資訊工程學系（115）",
        academic_year=115, total_required_credits=128,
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
        code_prefix=_PROGRAM_KEY, min_credits=9,
    )
    student = StudentRecord.objects.create(
        student_id="prog01", name="學程學生", department="CSIE", grade=4,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=major)
    StudentIdentityRecord.objects.create(student=student, requirement=program)
    return student, {
        "major": major,
        "required_rule": required_rule,
        "elective_rule": elective_rule,
        "program": program,
        "program_rule": program_rule,
    }


def _buckets(student: StudentRecord) -> dict[str, int]:
    return {
        b.code_prefix: b.earned_credits
        for b in StudentCreditBucketRecord.objects.filter(student=student)
    }


def test_program_bucket_key_is_not_prefix_matchable():
    # A '#'-joined key can never longest-prefix-match a real course code.
    key = program_bucket_key("CSC", _PROGRAM_CODE)
    assert key != "CSC"
    assert "#" in key


def test_dept_elective_csc_credit_does_not_flood_program_ring():
    # F30 core: a CSC 系選修 course the student took, that is NOT a 學程
    # course, must land in the 系選修 (CSC) bucket only — the 學程
    # isolation bucket stays empty.
    student, rules = _major_plus_program()
    dept_elective = _course("CSC5000")  # a 系選修 course, NOT a program course
    RequirementCourseRecord.objects.create(
        rule=rules["elective_rule"], course=dept_elective, is_required=False,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=dept_elective, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED, credits_earned=3,
    )

    sync_credit_buckets_from_completions(student)
    buckets = _buckets(student)

    assert buckets.get("CSC") == 3            # 系選修 accrues it
    assert buckets.get(_PROGRAM_KEY, 0) == 0  # 學程 ring NOT flooded


def test_program_designated_course_fills_program_and_keeps_dept_elective():
    # F30 + F32: a course designated by BOTH the 系選修 (elective link) and
    # the 學程 (required link) accrues into BOTH buckets — the 學程 ring
    # fills AND the 系選修 bucket is preserved (per-identity attribution).
    student, rules = _major_plus_program()
    shared = _course("CSC9016")
    RequirementCourseRecord.objects.create(
        rule=rules["elective_rule"], course=shared, is_required=False,
    )
    RequirementCourseRecord.objects.create(
        rule=rules["program_rule"], course=shared, is_required=True,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=shared, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED, credits_earned=3,
    )

    sync_credit_buckets_from_completions(student)
    buckets = _buckets(student)

    assert buckets.get("CSC") == 3            # 系選修 preserved
    assert buckets.get(_PROGRAM_KEY) == 3     # 學程 ring filled


def test_shared_course_counts_once_in_canonical_total_credits():
    # Blocker regression: F32 per-identity attribution writes the shared
    # course into BOTH the 系選修 (CSC) and 學程 isolation buckets, so the
    # bucket snapshot double-counts it (bucket_total == 6 for a single
    # 3-credit course). The canonical 已修總學分 must still count the course
    # ONCE (== 3); otherwise the F10 total-credit gate under-counts the
    # deficit and can flip 不可畢業 to 可畢業.
    student, rules = _major_plus_program()
    shared = _course("CSC9016")
    RequirementCourseRecord.objects.create(
        rule=rules["elective_rule"], course=shared, is_required=False,
    )
    RequirementCourseRecord.objects.create(
        rule=rules["program_rule"], course=shared, is_required=True,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=shared, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED, credits_earned=3,
    )

    sync_credit_buckets_from_completions(student)

    # The buckets legitimately double-list the course (per-identity rings)...
    assert sum(_buckets(student).values()) == 6
    # ...but the canonical total counts the real course credits once.
    assert load_student_total_completed_credits(student) == 3
    assert student_credit_totals(student) == (3, 128)


def test_program_only_course_never_touches_dept_bucket():
    # A course linked ONLY to the 學程 accrues into the isolation bucket,
    # not into the CSC 系選修 bucket, even though its code starts with CSC.
    student, rules = _major_plus_program()
    program_only = _course("CSC0023")
    RequirementCourseRecord.objects.create(
        rule=rules["program_rule"], course=program_only, is_required=True,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=program_only, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED, credits_earned=3,
    )

    sync_credit_buckets_from_completions(student)
    buckets = _buckets(student)

    assert buckets.get(_PROGRAM_KEY) == 3
    assert "CSC" not in buckets


# ---------------------------------------------------------------------------
# F32 — deterministic multi-identity attribution
# ---------------------------------------------------------------------------


def _link_shared_course_in_both(order: str) -> tuple[StudentRecord, str, str]:
    """Same student/course/identities; only the link INSERT order differs."""
    suffix = order
    # StudentRecord.student_id is max_length=16 (enforced by Postgres, not by
    # SQLite), so the per-case student id uses a short suffix.
    short = "maj" if order == "major_first" else "prg"
    major = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code=f"SU47-{suffix}", name="資訊工程學系",
        academic_year=115, total_required_credits=128,
    )
    elective_rule = RequirementRuleRecord.objects.create(
        requirement=major, name="系選修課程", code_prefix="CSC", min_credits=54,
    )
    program = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
        code=f"AI-{suffix}", name="人工智慧學程",
        academic_year=113, total_required_credits=9,
    )
    program_key = program_bucket_key("CSC", f"AI-{suffix}")
    program_rule = RequirementRuleRecord.objects.create(
        requirement=program, name="AI 核心課程",
        code_prefix=program_key, min_credits=9,
    )
    student = StudentRecord.objects.create(
        student_id=f"det-{short}", name="多身分學生", department="CSIE", grade=4,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=major)
    StudentIdentityRecord.objects.create(student=student, requirement=program)
    shared = _course(f"CSC9{suffix[:3]}")

    def link_major():
        RequirementCourseRecord.objects.create(
            rule=elective_rule, course=shared, is_required=False,
        )

    def link_program():
        RequirementCourseRecord.objects.create(
            rule=program_rule, course=shared, is_required=True,
        )

    if order == "major_first":
        link_major()
        link_program()
    else:
        link_program()
        link_major()
    return student, shared.code, program_key


def test_multi_identity_attribution_is_order_independent():
    # F32: regardless of the order the two links are inserted, the course
    # classifies into the SAME ordered set of buckets.
    student_a, code_a, key_a = _link_shared_course_in_both("major_first")
    student_b, code_b, key_b = _link_shared_course_in_both("program_first")

    overrides_a = load_student_bucket_overrides(student_a)[code_a]
    overrides_b = load_student_bucket_overrides(student_b)[code_b]

    # Priority order: 主修 (CSC) before 學程 (isolation key).
    assert overrides_a == ("CSC", key_a)
    assert overrides_b == ("CSC", key_b)


def test_overrides_ordered_by_identity_priority():
    # Same student re-read twice yields an identical, priority-ordered tuple.
    student, code, key = _link_shared_course_in_both("program_first")
    first = load_student_bucket_overrides(student)[code]
    second = load_student_bucket_overrides(student)[code]
    assert first == second == ("CSC", key)
