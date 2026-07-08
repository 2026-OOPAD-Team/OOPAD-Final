"""F31 — one canonical 已修/應修總學分 shared by every page.

Before this fix four pages each derived the total differently: the
course home used a hardcoded 128, UC-9 summed buckets over the Major's
``total_required_credits``, UC-6 summed ``rule.min_credits`` per identity
and UC-7 summed completed credits vs the graduation threshold. The same
student therefore read four different 已修/應修 numbers.

The canonical pair is ``load_student_total_completed_credits`` (已修) and
``graduation_credit_threshold`` (應修門檻). No page may hardcode 128.
"""
from __future__ import annotations

import json

import pytest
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

pytestmark = pytest.mark.django_db


# Deliberately NOT 128 so a lingering hardcoded constant is caught.
_GRADUATION_MINIMUM = 130
_COMPLETED_TOTAL = 100


def _student_with_major_and_completions() -> StudentRecord:
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-115", name="資訊工程學系（115）",
        academic_year=115, total_required_credits=_GRADUATION_MINIMUM,
    )
    RequirementRuleRecord.objects.create(
        requirement=requirement, name="系必修課程",
        code_prefix="CSU", min_credits=15,
    )
    student = StudentRecord.objects.create(
        student_id="canon01", name="總學分學生", department="CSIE", grade=4,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)
    course = CourseRecord.objects.create(
        code="CSU0001", name="已修佔位", credits=_COMPLETED_TOTAL,
        category="required", timeslots=[],
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        credits_earned=_COMPLETED_TOTAL,
    )
    return student


def _home_totals(client) -> tuple[int, int]:
    payload = json.loads(client.get(reverse("courses:home")).context["home_payload_json"])
    stats = payload["stats"]
    return stats["credits_done"], stats["credits_target"]


def _planner_totals(client) -> tuple[int, int]:
    summary = client.get(reverse("planner:future")).context["credit_summary"]
    return summary["total_earned"], summary["total_required"]


def _dashboard_totals(client) -> tuple[int, int]:
    context = client.get(reverse("graduation:dashboard")).context
    return context["total_completed_credits"], context["total_required_credits"]


def _feasibility_totals(client) -> tuple[int, int]:
    summary = client.get(reverse("graduation:feasibility")).context["feasibility_summary"]
    return summary["total_earned_credits"], summary["total_required_credits"]


def test_all_pages_agree_on_canonical_total_credits(client):
    _student_with_major_and_completions()

    home = _home_totals(client)
    planner = _planner_totals(client)
    dashboard = _dashboard_totals(client)
    feasibility = _feasibility_totals(client)

    # Every page reads the same (已修, 應修) pair.
    assert home == planner == dashboard == feasibility == (
        _COMPLETED_TOTAL, _GRADUATION_MINIMUM,
    )


def test_required_total_follows_the_course_structure_not_a_constant(client):
    # The 應修 figure must be the identity's total_required_credits (130),
    # never the historical hardcoded 128.
    _student_with_major_and_completions()
    for _earned, required in (
        _home_totals(client),
        _planner_totals(client),
        _dashboard_totals(client),
        _feasibility_totals(client),
    ):
        assert required == _GRADUATION_MINIMUM
        assert required != 128


def test_no_hardcoded_128_constant_in_courses_home():
    # The GRADUATION_CREDIT_TARGET = 128 constant is gone from the home view.
    import apps.courses.views as home_views

    assert not hasattr(home_views, "GRADUATION_CREDIT_TARGET")
