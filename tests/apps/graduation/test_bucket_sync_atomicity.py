"""P24 — the credit-bucket rewrite must be one atomic, conflict-safe unit.

``sync_credit_buckets_from_completions`` deleted every bucket row for the
student and then ``bulk_create``-d the new ones with no
``transaction.atomic``, no lock and no conflict handling, while the model
carries a unique constraint on (student, code_prefix). Every caller is a
user-triggered form POST with no double-submit guard, so:

* a request dying between the delete and the create left the student with
  zero bucket rows and an all-zero dashboard until the next sync, and
* two interleaved syncs made the second ``bulk_create`` raise
  ``IntegrityError`` — a raw 500 in production.

SQLite treats ``select_for_update`` as a no-op, so the lock itself cannot
be exercised here; the tests pin the two user-visible failures instead.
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
    StudentCreditBucketRecord,
    StudentIdentityRecord,
)
from apps.graduation.services import sync_credit_buckets_from_completions

pytestmark = pytest.mark.django_db


def _student_with_buckets(student_id: str = "p24a") -> StudentRecord:
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-115", name="資訊工程學系（115）",
        academic_year=115, total_required_credits=128,
    )
    RequirementRuleRecord.objects.create(
        requirement=requirement, name="系必修課程",
        code_prefix="CSU", min_credits=15,
    )
    student = StudentRecord.objects.create(
        student_id=student_id, name="學分桶學生", department="CSIE", grade=4,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)
    course = CourseRecord.objects.create(
        code="CSU0001", name="程式設計（一）", credits=3,
        category="required", timeslots=[],
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED, credits_earned=3,
    )
    sync_credit_buckets_from_completions(student)
    return student


def _buckets(student: StudentRecord) -> dict[str, int]:
    return {
        row.code_prefix: row.earned_credits
        for row in StudentCreditBucketRecord.objects.filter(student=student)
    }


def _login(client: Client, student: StudentRecord) -> None:
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)


def test_a_failed_rewrite_does_not_wipe_the_buckets(monkeypatch) -> None:
    student = _student_with_buckets()
    assert _buckets(student) == {"CSU": 3}

    def dying_request(*args, **kwargs):
        raise RuntimeError("connection dropped mid-request")

    monkeypatch.setattr(
        StudentCreditBucketRecord.objects, "bulk_create", dying_request,
    )

    with pytest.raises(RuntimeError):
        sync_credit_buckets_from_completions(student)

    # Without the atomic block the delete had already committed and the
    # dashboard read all zeros until the next successful sync.
    assert _buckets(student) == {"CSU": 3}


def test_a_competing_rewrite_in_the_window_does_not_raise(monkeypatch) -> None:
    student = _student_with_buckets()
    original_bulk_create = StudentCreditBucketRecord.objects.bulk_create

    def racing_bulk_create(objs, *args, **kwargs):
        # The competing submit finished its own delete + rewrite in the
        # window between our delete and our create, so the unique
        # (student, code_prefix) key is already taken when we arrive.
        StudentCreditBucketRecord.objects.create(
            student=student, code_prefix="CSU", earned_credits=99,
        )
        return original_bulk_create(objs, *args, **kwargs)

    monkeypatch.setattr(
        StudentCreditBucketRecord.objects, "bulk_create", racing_bulk_create,
    )

    sync_credit_buckets_from_completions(student)

    # No IntegrityError (a raw 500 in production) and the recomputed value
    # wins over the row the other request left behind.
    assert _buckets(student) == {"CSU": 3}


def test_repeated_join_posts_stay_idempotent(client) -> None:
    student = _student_with_buckets("p24post")
    _login(client, student)
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MINOR,
        code="MATH-MINOR", name="數學輔系",
        academic_year=113, total_required_credits=20,
    )
    RequirementRuleRecord.objects.create(
        requirement=requirement, name="輔系必修",
        code_prefix="MATH", min_credits=20,
    )

    for _ in range(3):
        response = client.post(
            reverse("graduation:identity-join"),
            {"requirement_code": requirement.code},
        )
        assert response.status_code == 302

    assert _buckets(student) == {"CSU": 3}


# ---------------------------------------------------------------------------
# Double-submit guard on the three forms that trigger a resync.
# ---------------------------------------------------------------------------


def _joinable_program() -> GraduationRequirementRecord:
    program = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
        code="AI-PROG-113", name="人工智慧學程",
        academic_year=113, total_required_credits=9,
    )
    rule = RequirementRuleRecord.objects.create(
        requirement=program, name="AI 核心課程",
        code_prefix="AIP", min_credits=9,
    )
    course = CourseRecord.objects.create(
        code="AIP0001", name="機器學習", credits=3,
        category="elective", timeslots=[],
    )
    from apps.graduation.models import RequirementCourseRecord

    RequirementCourseRecord.objects.create(
        rule=rule, course=course, is_required=True,
    )
    return program


@pytest.mark.parametrize("user_agent", ["", "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0)"])
def test_dashboard_identity_forms_carry_the_double_submit_guard(
    client, user_agent: str,
) -> None:
    student = _student_with_buckets("p24guard" + str(len(user_agent)))
    _login(client, student)
    GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MINOR,
        code="MATH-MINOR", name="數學輔系",
        academic_year=113, total_required_credits=20,
    )

    extra = {"HTTP_USER_AGENT": user_agent} if user_agent else {}
    content = client.get(reverse("graduation:dashboard"), **extra).content.decode()

    # 設定身分別 (join) and 移除 (leave) both rewrite the bucket table.
    assert content.count("data-submit-once") >= 2
    assert "data-submit-once-script" in content


def test_programs_join_form_carries_the_double_submit_guard(client) -> None:
    student = _student_with_buckets("p24prog")
    _login(client, student)
    _joinable_program()

    content = client.get(reverse("graduation:programs")).content.decode()

    assert "加入規劃" in content
    assert "data-submit-once" in content
    assert "data-submit-once-script" in content


def test_mobile_programs_join_form_carries_the_double_submit_guard(client) -> None:
    student = _student_with_buckets("p24progm")
    _login(client, student)
    _joinable_program()

    content = client.get(
        reverse("graduation:programs"),
        HTTP_USER_AGENT="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0)",
    ).content.decode()

    assert "加入規劃" in content
    assert "data-submit-once" in content
    assert "data-submit-once-script" in content
