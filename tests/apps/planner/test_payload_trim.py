"""Performance regression tests for the planner payloads.

After loading the full NTNU catalog (13K+ rows) into production we found
that PlannerView, CompareView, EmptySlotsView, and SimulateView all
either embedded the whole catalog into their HTML payload (2.5–3 MB
each) or did a per-course count query inside a Python loop (22 s page
load on SimulateView). These tests pin the trimmed shapes so a future
refactor can't silently re-introduce the bloat.
"""
from __future__ import annotations

import json

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.core import semester as current_semester
from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.planner.models import TimetableVersionRecord

pytestmark = pytest.mark.django_db


def _seed_student_with_two_courses() -> StudentRecord:
    teacher = TeacherRecord.objects.create(
        name="林教授",
        email="lin@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )
    course_a = CourseRecord.objects.create(
        code="CSIE2110",
        name="資料結構",
        credits=3,
        teacher=teacher,
        category="required",
        timeslots=[{"day": 1, "period": 3}, {"day": 1, "period": 4}],
        capacity=40,
    )
    course_b = CourseRecord.objects.create(
        code="CSIE2120",
        name="演算法",
        credits=3,
        teacher=teacher,
        category="elective",
        timeslots=[{"day": 2, "period": 3}],
        capacity=50,
    )
    student = StudentRecord.objects.create(
        student_id="s001",
        name="黃以謙",
        department="CSIE",
        grade=2,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course_a,
        semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course_b,
        semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )
    # Add an unrelated catalog row that the trim must NOT bleed into the
    # payload. We park it in the "required" category and on a slot the
    # student already occupies so the candidate suggester (which only
    # picks elective / ge categories on unoccupied slots) skips it.
    # ``BID0074`` is the canary the assertions below check for.
    CourseRecord.objects.create(
        code="BID0074",
        name="Noise (must not leak)",
        credits=2,
        teacher=teacher,
        category="required",
        timeslots=[{"day": 1, "period": 3}],
        capacity=30,
    )
    return student


# ---------------------------------------------------------------------------
# Bug 1 — PlannerView payload trim
# ---------------------------------------------------------------------------


def test_planner_payload_only_contains_relevant_courses(client) -> None:
    """``planner_payload.all_courses`` must NOT embed the full catalog.

    Pre-fix: PlannerView dumped every CourseRecord into the payload so
    the React app could resolve any code → display dict. That made the
    page 2.5 MB after the real NTNU catalog landed. The fix trims to
    only the codes the planner actually references (enrolled + planned
    + version-referenced + slot=... query).
    """
    _seed_student_with_two_courses()
    response = client.get("/planner/")
    assert response.status_code == 200
    payload = json.loads(response.context["planner_payload"])
    codes_in_payload = {c["code"] for c in payload["all_courses"]}
    # The student's enrolled course MUST be present (React looks it up).
    assert "CSIE2110" in codes_in_payload
    assert "CSIE2120" in codes_in_payload
    # An unrelated catalog course MUST NOT bleed through.
    assert "BID0074" not in codes_in_payload


def test_planner_payload_includes_slot_query_course(client) -> None:
    """A course mentioned via ``?slot=<bucket>:<code>`` must reach the
    payload's ``all_courses`` lookup so the React grid can render it."""
    _seed_student_with_two_courses()
    teacher = TeacherRecord.objects.first()
    CourseRecord.objects.create(
        code="GEAI1001",
        name="藝術與生活",
        credits=2,
        teacher=teacher,
        category="ge",
        timeslots=[{"day": 3, "period": 5}],
        capacity=30,
    )
    response = client.get("/planner/?slot=wed5:GEAI1001")
    payload = json.loads(response.context["planner_payload"])
    codes = {c["code"] for c in payload["all_courses"]}
    assert "GEAI1001" in codes


# ---------------------------------------------------------------------------
# Bug 2 — CompareView payload trim
# ---------------------------------------------------------------------------


def test_compare_payload_trimmed(client) -> None:
    """CompareView must only embed plan-referenced courses, not the
    whole catalog."""
    _seed_student_with_two_courses()
    response = client.get("/planner/compare/")
    assert response.status_code == 200
    payload = json.loads(response.context["compare_payload"])
    codes_in_payload = {c["code"] for c in payload["all_courses"]}
    # Base-enrolled codes must be present.
    assert "CSIE2110" in codes_in_payload
    # Unrelated noise must not be.
    assert "BID0074" not in codes_in_payload


def test_compare_payload_with_saved_versions_includes_their_codes(client) -> None:
    """Saved TimetableVersionRecord codes must reach ``all_courses``."""
    student = _seed_student_with_two_courses()
    teacher = TeacherRecord.objects.first()
    CourseRecord.objects.create(
        code="EXTRA001",
        name="Extra Course",
        credits=2,
        teacher=teacher,
        category="elective",
        timeslots=[{"day": 4, "period": 1}],
        capacity=20,
    )
    TimetableVersionRecord.objects.create(
        student=student,
        version_id="v-saved-1",
        course_codes=["CSIE2110", "EXTRA001"],
        is_active=True,
    )
    response = client.get("/planner/compare/")
    payload = json.loads(response.context["compare_payload"])
    codes = {c["code"] for c in payload["all_courses"]}
    assert "EXTRA001" in codes


# ---------------------------------------------------------------------------
# Bug 3 — EmptySlotsView recommendation cap
# ---------------------------------------------------------------------------


def test_empty_slots_capped_at_30(client) -> None:
    """SlotRecommender returns hundreds of overlapping-slot courses; the
    view caps the displayed list at 30 so the page doesn't render a
    3 MB block of course cards."""
    _seed_student_with_two_courses()
    teacher = TeacherRecord.objects.first()
    # Seed 50 candidate courses, all parked on the same empty slot
    # (Wed period 5 — the student doesn't occupy it). The recommender
    # should return all 50, but the view should hand off at most 30.
    for i in range(50):
        CourseRecord.objects.create(
            code=f"REC{i:04d}",
            name=f"Filler {i}",
            credits=2,
            teacher=teacher,
            category="elective",
            timeslots=[{"day": 3, "period": 5}],
            capacity=30,
        )
    response = client.get("/planner/empty-slots/")
    assert response.status_code == 200
    payload = json.loads(response.context["empty_slots_payload"])
    assert len(payload["recommendations"]) <= 30
    assert response.context["recommendation_count"] <= 30


# ---------------------------------------------------------------------------
# Bug 4 — SimulateView N+1 fix
# ---------------------------------------------------------------------------


def test_simulator_uses_annotated_count(client) -> None:
    """SimulateView used to issue 1 query per CourseRecord (~13K queries
    in production). The fix annotates the applicant count in a single
    aggregate query and scopes the count to the simulation targets."""
    _seed_student_with_two_courses()
    teacher = TeacherRecord.objects.first()
    # Add more catalog rows so a regression would be visible: if the
    # view falls back to per-course counts, query count blows past the
    # threshold regardless of how many courses we actually simulate.
    for i in range(40):
        CourseRecord.objects.create(
            code=f"BULK{i:04d}",
            name=f"Bulk {i}",
            credits=2,
            teacher=teacher,
            category="elective",
            timeslots=[{"day": 5, "period": 7}],
            capacity=30,
        )
    with CaptureQueriesContext(connection) as ctx:
        response = client.get("/planner/simulate/")
    assert response.status_code == 200
    # 10 is a generous ceiling — the trimmed-target path issues a small
    # constant number of queries (auth + middleware + 1 annotated count
    # + 1 course lookup). The old N+1 implementation produced > 40
    # queries even with this small seed.
    assert len(ctx.captured_queries) < 10, (
        f"too many queries ({len(ctx.captured_queries)}); "
        "regression of UC-14 N+1 fix?"
    )
