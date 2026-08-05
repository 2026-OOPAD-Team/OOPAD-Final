"""P5 修復: migration 0006 之前同步的學分桶被讀成 0.

``0006_isolate_program_bucket_keys`` re-keyed every PROGRAM rule
``code_prefix`` to ``prefix#program_code`` but only widened the bucket
column — no ``RunPython`` step touched the ``StudentCreditBucketRecord``
rows that had already been written. A student who synced before that
deploy therefore still carries a bucket under the bare prefix while every
read path (``load_student_taken_credits`` → ``CreditRule.evaluate`` /
``_build_identity_progress``) looks the isolated key up, so the 學程 ring
shows 0 earned with a full deficit.

The repair may NOT rename bucket keys in place (the bare "CSC" key is
legitimately shared with the 系選修 rule). ``resync_credit_buckets``
instead re-runs the existing per-student sync, which deletes and
recomputes that student's rows from their completed enrollments.
"""
from __future__ import annotations

from io import StringIO

import pytest
from django.core.management import call_command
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
    StudentCreditBucketRecord,
    StudentIdentityRecord,
)
from apps.graduation.services import (
    program_bucket_key,
    sync_credit_buckets_from_completions,
)

pytestmark = pytest.mark.django_db

_PROGRAM_CODE = "AI-PROG-113"
_PROGRAM_NAME = "人工智慧學程"
_PROGRAM_KEY = program_bucket_key("CSC", _PROGRAM_CODE)

# 主修 (MAJOR) re-keying: ``import_course_structure`` runs on every deploy
# and update_or_creates each rule's ``code_prefix`` keyed on
# (requirement, name). When every 系選修 course shares the 系必修 prefix it
# switches that rule to the synthetic ``prefix#E`` key
# (apps/graduation/services.py:851-857), stranding buckets written under
# the bare prefix exactly as migration 0006 did for 學程 students.
_MAJOR_PREFIX = "EDU"
_MAJOR_ELECTIVE_KEY = f"{_MAJOR_PREFIX}#E"


def _course(code: str, credits: int = 3) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=code, credits=credits, category="elective", timeslots=[],
    )


def _program_identity(code: str = _PROGRAM_CODE) -> GraduationRequirementRecord:
    """學程 whose rule already carries the post-migration isolation key."""
    program = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
        code=code, name=_PROGRAM_NAME,
        academic_year=113, total_required_credits=3,
    )
    RequirementRuleRecord.objects.create(
        requirement=program, name="AI 核心課程",
        code_prefix=program_bucket_key("CSC", code), min_credits=3,
    )
    return program


def _stale_student(student_id: str = "p5stale") -> StudentRecord:
    """A 資工 major + AI 學程 student whose buckets predate migration 0006."""
    major = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-115", name="資訊工程學系（115）",
        academic_year=115, total_required_credits=128,
    )
    elective_rule = RequirementRuleRecord.objects.create(
        requirement=major, name="系選修課程", code_prefix="CSC", min_credits=54,
    )
    program = _program_identity()
    program_rule = RequirementRuleRecord.objects.get(requirement=program)

    student = StudentRecord.objects.create(
        student_id=student_id, name="學程學生", department="CSIE", grade=4,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=major)
    StudentIdentityRecord.objects.create(student=student, requirement=program)

    dept_elective = _course("CSC5000")
    program_course = _course("CSC0023")
    RequirementCourseRecord.objects.create(
        rule=elective_rule, course=dept_elective, is_required=False,
    )
    RequirementCourseRecord.objects.create(
        rule=program_rule, course=program_course, is_required=True,
    )
    for course in (dept_elective, program_course):
        StudentCourseEnrollmentRecord.objects.create(
            student=student, course=course, semester="113-2",
            status=StudentCourseEnrollmentRecord.Status.COMPLETED, credits_earned=3,
        )

    # Pre-migration bucket state: both rules were keyed on the bare "CSC"
    # prefix back then, so the old sync wrote ONE row holding all 6 credits.
    StudentCreditBucketRecord.objects.filter(student=student).delete()
    StudentCreditBucketRecord.objects.create(
        student=student, code_prefix="CSC", earned_credits=6,
    )
    return student


def _major_student(student_id: str, *, stranded: bool) -> StudentRecord:
    """主修-only student whose 系選修 rule now carries the ``#E`` key.

    ``stranded=True`` reproduces the pre-re-key bucket state: one row under
    the bare ``EDU`` prefix holding both courses' credits, which the
    ``EDU#E`` rule can no longer see. ``stranded=False`` writes the state
    the current rules ask for, via the real sync.
    """
    major = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU10-U1-115", name="教育學系（115）",
        academic_year=115, total_required_credits=128,
    )
    required_rule = RequirementRuleRecord.objects.create(
        requirement=major, name="系必修課程",
        code_prefix=_MAJOR_PREFIX, min_credits=30,
    )
    elective_rule = RequirementRuleRecord.objects.create(
        requirement=major, name="系選修課程",
        code_prefix=_MAJOR_ELECTIVE_KEY, min_credits=20,
    )

    student = StudentRecord.objects.create(
        student_id=student_id, name="主修學生", department="EDU", grade=3,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=major)

    required_course = _course("EDU1001")
    elective_course = _course("EDU2002")
    RequirementCourseRecord.objects.create(
        rule=required_rule, course=required_course, is_required=True,
    )
    RequirementCourseRecord.objects.create(
        rule=elective_rule, course=elective_course, is_required=False,
    )
    for course in (required_course, elective_course):
        StudentCourseEnrollmentRecord.objects.create(
            student=student, course=course, semester="113-2",
            status=StudentCourseEnrollmentRecord.Status.COMPLETED,
            credits_earned=3,
        )

    StudentCreditBucketRecord.objects.filter(student=student).delete()
    if stranded:
        StudentCreditBucketRecord.objects.create(
            student=student, code_prefix=_MAJOR_PREFIX, earned_credits=6,
        )
    else:
        sync_credit_buckets_from_completions(student)
    return student


def _buckets(student: StudentRecord) -> dict[str, int]:
    return {
        row.code_prefix: row.earned_credits
        for row in StudentCreditBucketRecord.objects.filter(student=student)
    }


def _bucket_rows(student: StudentRecord) -> list[tuple[int, str, int]]:
    return sorted(
        StudentCreditBucketRecord.objects
        .filter(student=student)
        .values_list("id", "code_prefix", "earned_credits")
    )


def _program_progress(client: Client) -> dict:
    response = client.get(reverse("graduation:dashboard"))
    assert response.status_code == 200
    return next(
        item for item in response.context["identity_progress"]
        if item["name"] == _PROGRAM_NAME
    )


def test_dashboard_reads_zero_before_repair_and_correct_after(client):
    student = _stale_student()

    before = _program_progress(client)
    # The stale "CSC" row is invisible to the isolated key the rule now asks
    # for, so the ring reads 0 earned with the full 3-credit deficit.
    assert before["categories"][0]["earned_credits"] == 0
    assert before["categories"][0]["deficit"] == 3
    assert before["earned_credits"] == 0

    call_command("resync_credit_buckets")

    after = _program_progress(client)
    assert after["categories"][0]["earned_credits"] == 3
    assert after["categories"][0]["deficit"] == 0
    assert after["earned_credits"] == 3
    # Keys are recomputed, never renamed: the 系選修 bucket keeps the bare
    # prefix and holds only the course the 系選修 rule designates.
    assert _buckets(student) == {"CSC": 3, _PROGRAM_KEY: 3}


def test_second_run_changes_nothing(client):
    student = _stale_student()
    call_command("resync_credit_buckets")
    repaired_rows = _bucket_rows(student)

    out = StringIO()
    call_command("resync_credit_buckets", stdout=out)

    # Identical rows INCLUDING primary keys — an already-correct student is
    # not churned through a delete/insert cycle on every run.
    assert _bucket_rows(student) == repaired_rows
    assert "re-synced 0 of 1 students" in out.getvalue()


def test_dry_run_reports_without_writing(client):
    student = _stale_student()

    out = StringIO()
    call_command("resync_credit_buckets", "--dry-run", stdout=out)

    output = out.getvalue()
    assert "would re-sync 1 of 1 students" in output
    assert "--dry-run" in output
    assert _buckets(student) == {"CSC": 6}


@pytest.mark.django_db(transaction=True)
def test_dry_run_rolls_back_outside_a_wrapping_transaction():
    # The other tests run inside pytest-django's atomic wrapper, so the
    # command's own ``atomic`` block is a savepoint. Production runs it as
    # the OUTERMOST transaction, where ``set_rollback`` issues a real
    # ROLLBACK — exercise that path too before trusting --dry-run on prod.
    student = _stale_student("p5notx")

    call_command("resync_credit_buckets", "--dry-run", stdout=StringIO())

    assert _buckets(student) == {"CSC": 6}

    call_command("resync_credit_buckets", stdout=StringIO())

    assert _buckets(student) == {"CSC": 3, _PROGRAM_KEY: 3}


def test_student_without_completed_rows_keeps_seeded_buckets():
    # Directly-seeded / fixture buckets with no COMPLETED enrollment rows
    # must be left alone: the sync would delete them and write nothing back.
    program = _program_identity("AI-PROG-114")
    student = StudentRecord.objects.create(
        student_id="p5seeded", name="種子學生", department="CSIE", grade=2,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=program)
    StudentCreditBucketRecord.objects.create(
        student=student, code_prefix="CSC", earned_credits=6,
    )

    out = StringIO()
    call_command("resync_credit_buckets", stdout=out)

    assert _buckets(student) == {"CSC": 6}
    assert "skipped 1 with no completed enrollment rows" in out.getvalue()


# ---------------------------------------------------------------------------
# Detection must key on the stored bucket keys, not on the identity type:
# every identity type is re-keyable through ``import_course_structure``.
# ---------------------------------------------------------------------------


def test_major_student_with_stranded_bucket_is_repaired():
    student = _major_student("p5major", stranded=True)

    out = StringIO()
    call_command("resync_credit_buckets", stdout=out)

    assert "re-synced 1 of 1 students" in out.getvalue()
    # The stranded row is split back into the two keys the current rules
    # ask for; the ``#E`` elective bucket stops reading 0.
    assert _buckets(student) == {_MAJOR_PREFIX: 3, _MAJOR_ELECTIVE_KEY: 3}


def test_major_student_dry_run_reports_without_writing():
    student = _major_student("p5majordry", stranded=True)

    out = StringIO()
    call_command("resync_credit_buckets", "--dry-run", stdout=out)

    output = out.getvalue()
    assert "would re-sync 1 of 1 students" in output
    assert "--dry-run" in output
    assert _buckets(student) == {_MAJOR_PREFIX: 6}


def test_healthy_major_student_is_scanned_and_left_untouched():
    student = _major_student("p5healthy", stranded=False)
    rows_before = _bucket_rows(student)
    assert rows_before, "fixture must give the student real bucket rows"

    out = StringIO()
    call_command("resync_credit_buckets", stdout=out)

    # Scanned (so the widened detection really reaches a 主修 student) but
    # not repaired, and the rows keep their primary keys — no delete/insert
    # churn on a healthy database.
    assert "re-synced 0 of 1 students" in out.getvalue()
    assert _bucket_rows(student) == rows_before


def test_student_whose_courses_match_no_rule_keeps_buckets():
    # Completed rows exist, but no course resolves to a bucket under the
    # current rules, so a recompute would delete every row and write
    # nothing back. A re-key strand always leaves at least one reachable
    # key, so this is legacy data the command must not wipe.
    major = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU99-U1-115", name="物理學系（115）",
        academic_year=115, total_required_credits=128,
    )
    RequirementRuleRecord.objects.create(
        requirement=major, name="系必修課程", code_prefix="PHY", min_credits=30,
    )
    student = StudentRecord.objects.create(
        student_id="p5legacy", name="舊資料學生", department="EDU", grade=4,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=major)
    unmatched = _course("EDU1001")
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=unmatched, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED, credits_earned=3,
    )
    StudentCreditBucketRecord.objects.filter(student=student).delete()
    StudentCreditBucketRecord.objects.create(
        student=student, code_prefix="EDU", earned_credits=30,
    )

    out = StringIO()
    call_command("resync_credit_buckets", stdout=out)

    assert _buckets(student) == {"EDU": 30}
    assert (
        "skipped 1 whose completed courses match no current rule"
        in out.getvalue()
    )
