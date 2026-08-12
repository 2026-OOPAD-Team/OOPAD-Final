"""``close_term`` — settle a finished term's enrollment rows.

``StudentCourseEnrollmentRecord``'s own docstring promises
``enrolled --(finish term)--> completed`` but nothing implemented it: a
grep over every management command found only ``seed_data`` and
``resync_credit_buckets`` touching COMPLETED. So when a term ended, its
rows stayed ENROLLED forever, with two measured consequences:

1. The active-schedule queries are current-term scoped, so a 114-2 row
   correctly drops off 當前課表 — but the 歷年學期 panel was built from
   COMPLETED rows only, so it rendered 尚無歷史學期紀錄 and the student
   saw an empty timetable the morning after the rollover.
2. Graduation credit accrual counts COMPLETED rows only, so nobody's
   114-2 courses ever counted toward their degree.

This command closes a finished term. It is the only write path in the
repo that rewrites real student history, so the gates below are the
point of the tests, not decoration: it refuses the configured term and
anything after it, it is idempotent, and ``--dry-run`` writes nothing.
"""
from __future__ import annotations

from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.core import semester as current_semester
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
from apps.graduation.services import load_student_total_completed_credits

pytestmark = pytest.mark.django_db

Status = StudentCourseEnrollmentRecord.Status

# One term strictly before whatever ``apps.core.semester`` is configured
# with, so these tests keep meaning after the next rollover.
PAST_TERM = "113-2"


def _course(code: str, credits: int = 3) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=code, credits=credits, category="elective", timeslots=[],
    )


def _student(student_id: str = "ct001") -> StudentRecord:
    return StudentRecord.objects.create(
        student_id=student_id, name="結算學生", department="CSIE", grade=4,
    )


def _row(student, course, *, semester=PAST_TERM, status=Status.ENROLLED):
    return StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester=semester, status=status,
    )


def _statuses() -> dict[int, str]:
    return dict(
        StudentCourseEnrollmentRecord.objects.values_list("id", "status")
    )


def _run(*args: str) -> str:
    out = StringIO()
    call_command("close_term", *args, stdout=out)
    return out.getvalue()


def _major_student() -> tuple[StudentRecord, CourseRecord, str]:
    """A 資工 major whose 系選修 rule buckets ``CSC`` courses."""
    major = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-115", name="資訊工程學系（115）",
        academic_year=115, total_required_credits=128,
    )
    rule = RequirementRuleRecord.objects.create(
        requirement=major, name="系選修課程", code_prefix="CSC", min_credits=54,
    )
    student = _student()
    StudentIdentityRecord.objects.create(student=student, requirement=major)
    course = _course("CSC5000")
    RequirementCourseRecord.objects.create(
        rule=rule, course=course, is_required=False,
    )
    return student, course, "CSC"


# ---------------------------------------------------------------------------
# 1. A past-term ENROLLED row settles and starts counting toward graduation
# ---------------------------------------------------------------------------


def test_past_term_enrolled_row_becomes_completed():
    student = _student()
    row = _row(student, _course("CSU0013"))

    _run("--term", PAST_TERM)

    row.refresh_from_db()
    assert row.status == Status.COMPLETED


def test_closing_a_term_starts_its_credits_counting_toward_graduation():
    """The 114-2 courses nobody's degree ever counted (consequence 2)."""
    student, course, prefix = _major_student()
    _row(student, course)

    assert load_student_total_completed_credits(student) == 0

    _run("--term", PAST_TERM)

    assert load_student_total_completed_credits(student) == 3
    # The 學分桶 snapshot the UC-6 rings read must move with it, or the
    # dashboard keeps showing 0 earned on a rule the student has satisfied.
    assert StudentCreditBucketRecord.objects.get(
        student=student, code_prefix=prefix,
    ).earned_credits == 3


def test_a_current_term_row_is_left_alone_when_a_past_term_closes():
    student = _student()
    current = _row(
        student, _course("CSU0018"), semester=current_semester.CODE,
    )

    _run("--term", PAST_TERM)

    current.refresh_from_db()
    assert current.status == Status.ENROLLED


# ---------------------------------------------------------------------------
# 2. Per-status settlement rules
# ---------------------------------------------------------------------------


def test_past_term_planned_row_becomes_dropped():
    """A plan for a term that has ended can never be acted on.

    It must NOT become COMPLETED — the student never enrolled, so
    awarding the credits would be a fabricated transcript. DROPPED is the
    existing terminal "not taken, earns nothing" state, and it is also
    what takes the row out of ``build_graduation_plan``'s
    ``planned_course_semesters`` map, which today still believes the
    course is scheduled in a term that is over.
    """
    student = _student()
    row = _row(student, _course("CSU0031"), status=Status.PLANNED)

    _run("--term", PAST_TERM)

    row.refresh_from_db()
    assert row.status == Status.DROPPED


def test_dropped_and_completed_rows_are_left_alone():
    student = _student()
    dropped = _row(student, _course("CSU0040"), status=Status.DROPPED)
    completed = _row(student, _course("CSU0041"), status=Status.COMPLETED)

    _run("--term", PAST_TERM)

    dropped.refresh_from_db()
    completed.refresh_from_db()
    assert dropped.status == Status.DROPPED
    assert completed.status == Status.COMPLETED


# ---------------------------------------------------------------------------
# 3. Refusals — the term being closed must already be over
# ---------------------------------------------------------------------------


def test_refuses_to_close_the_current_term():
    student = _student()
    row = _row(student, _course("CSU0013"), semester=current_semester.CODE)

    with pytest.raises(CommandError) as excinfo:
        _run("--term", current_semester.CODE)

    assert current_semester.CODE in str(excinfo.value)
    row.refresh_from_db()
    assert row.status == Status.ENROLLED


def test_refuses_to_close_a_future_term():
    future = f"{current_semester.YEAR + 1}-1"
    student = _student()
    row = _row(student, _course("CSU0013"), semester=future)

    with pytest.raises(CommandError) as excinfo:
        _run("--term", future)

    assert future in str(excinfo.value)
    row.refresh_from_db()
    assert row.status == Status.ENROLLED


def test_refuses_a_malformed_term():
    with pytest.raises(CommandError):
        _run("--term", "not-a-term")


# ---------------------------------------------------------------------------
# 4. Idempotence and --dry-run
# ---------------------------------------------------------------------------


def test_running_twice_changes_nothing():
    student = _student()
    _row(student, _course("CSU0013"))
    _row(student, _course("CSU0031"), status=Status.PLANNED)
    _row(student, _course("CSU0040"), status=Status.DROPPED)

    _run("--term", PAST_TERM)
    after_first = _statuses()

    second = _run("--term", PAST_TERM)

    assert _statuses() == after_first
    assert "enrolled -> completed     0" in second
    assert "planned -> dropped        0" in second
    # A re-run must not claim graduation numbers moved when they did not.
    assert "already closed" in second
    assert "will jump" not in second


def test_dry_run_writes_nothing_but_reports_the_real_counts():
    student = _student()
    _row(student, _course("CSU0013"))
    _row(student, _course("CSU0031"), status=Status.PLANNED)
    before = _statuses()

    output = _run("--term", PAST_TERM, "--dry-run")

    assert _statuses() == before
    assert "enrolled -> completed     1" in output
    assert "planned -> dropped        1" in output
    assert "Nothing was written" in output


# ---------------------------------------------------------------------------
# 5. --resync-only, the second half of the undo procedure
# ---------------------------------------------------------------------------


def test_resync_only_rebuilds_buckets_without_touching_any_status():
    student, course, prefix = _major_student()
    row = _row(student, course, status=Status.COMPLETED)
    StudentCreditBucketRecord.objects.filter(student=student).delete()

    _run("--term", PAST_TERM, "--resync-only")

    row.refresh_from_db()
    assert row.status == Status.COMPLETED
    assert StudentCreditBucketRecord.objects.get(
        student=student, code_prefix=prefix,
    ).earned_credits == 3


def test_resync_only_leaves_an_unsettled_row_unsettled():
    student = _student()
    row = _row(student, _course("CSU0013"))

    output = _run("--term", PAST_TERM, "--resync-only")

    row.refresh_from_db()
    assert row.status == Status.ENROLLED
    assert "No enrollment status was changed" in output


def test_resync_only_still_refuses_the_current_term():
    with pytest.raises(CommandError):
        _run("--term", current_semester.CODE, "--resync-only")


def test_report_names_every_status_and_the_undo_procedure():
    student = _student()
    _row(student, _course("CSU0013"))
    _row(student, _course("CSU0041"), status=Status.COMPLETED)

    output = _run("--term", PAST_TERM)

    assert "enrolled -> completed     1" in output
    assert "completed (unchanged)     1" in output
    assert "dropped (unchanged)       0" in output
    # Rewriting real student history must be reversible in principle, so
    # the command tells the operator how before and after it writes.
    assert "close_term_backup" in output
