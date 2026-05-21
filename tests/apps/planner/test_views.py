"""Smoke tests for Group B+D+F views.

Cover the 4 UCs whose views were wired up to domain logic in this PR:
UC-3 PlannerView, UC-5 EditView, UC-10 EmptySlotsView, UC-14 SimulateView.

Each test confirms the view renders 200 and exposes the expected JSON
payload key so the React front-end has a stable contract to consume.
"""
from __future__ import annotations

import json

import pytest

from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)

pytestmark = pytest.mark.django_db


def _seed_student_with_courses() -> StudentRecord:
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
        semester="2026-1",
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course_b,
        semester="2026-1",
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )
    return student


# ---------------------------------------------------------------------------
# UC-3 — PlannerView
# ---------------------------------------------------------------------------


def test_planner_view_with_no_student_returns_unavailable_payload(client) -> None:
    response = client.get("/planner/")
    assert response.status_code == 200
    payload = json.loads(response.context["planner_payload"])
    # Anonymous payload signals unavailability but still provides empty
    # lists for the React app so it can render an empty state without
    # special-casing missing keys.
    assert payload["available"] is False
    assert payload["reason"] == "no-student-record"
    assert payload["enrolled_codes"] == []
    assert payload["candidate_buckets"] == []
    assert payload["versions"] == []


def test_planner_view_with_student_returns_versions(client) -> None:
    _seed_student_with_courses()
    response = client.get("/planner/")
    assert response.status_code == 200
    payload = json.loads(response.context["planner_payload"])
    assert payload["available"] is True
    assert payload["student"]["student_id"] == "s001"
    # No candidate slots in the URL → 1 empty product → 1 version with the
    # student's already-enrolled courses.
    assert response.context["version_count"] == 1


def test_planner_view_seeds_candidates_from_query_string(client) -> None:
    _seed_student_with_courses()
    # Add a NEW course not yet enrolled, so it can be a real candidate.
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
    assert response.status_code == 200
    payload = json.loads(response.context["planner_payload"])
    # Bucket shape: {id, label, candidates: [course_code, ...], picked}.
    matching = [b for b in payload["candidate_buckets"] if b["id"] == "wed5"]
    assert matching, "expected query-string bucket to land in candidate_buckets"
    assert "GEAI1001" in matching[0]["candidates"]
    # 2 versions: one with the candidate, one without.
    assert response.context["version_count"] == 2


# ---------------------------------------------------------------------------
# UC-4 — CompareView
# ---------------------------------------------------------------------------


def test_compare_view_with_no_student_returns_unavailable_payload(client) -> None:
    response = client.get("/planner/compare/")
    assert response.status_code == 200
    payload = json.loads(response.context["compare_payload"])
    assert payload["available"] is False
    assert payload["plans"] == []


def test_compare_view_synthesizes_demo_plans_when_no_saved_versions(client) -> None:
    """A student with no saved TimetableVersionRecord rows still sees a
    side-by-side comparison — the view synthesizes plan A/B/C from their
    enrollment + electives so the page is never empty."""
    _seed_student_with_courses()
    response = client.get("/planner/compare/")
    assert response.status_code == 200
    payload = json.loads(response.context["compare_payload"])
    assert payload["available"] is True
    plans = payload["plans"]
    assert len(plans) == 3
    # Each plan has a summary block with the computed deltas the React
    # CompareApp consumes.
    for plan in plans:
        assert "summary" in plan
        assert "credits" in plan["summary"]
        assert "empty" in plan["summary"]
        assert "conflicts" in plan["summary"]
        assert "added" in plan["summary"]
        assert "removed" in plan["summary"]
    # Exactly one plan is flagged as the base for diff comparisons.
    bases = [p for p in plans if p["is_base"]]
    assert len(bases) == 1


# ---------------------------------------------------------------------------
# UC-5 — EditView
# ---------------------------------------------------------------------------


def test_edit_view_shows_current_draft_when_no_persisted_versions(client) -> None:
    """Without any saved TimetableVersionRecord rows, the edit page
    falls back to a one-step snapshot built from the student's current
    enrolment so the timeline isn't empty for a logged-in user. (Pre-
    fix the view synthesized fake "v1-draft" / "v2-current" sample
    versions on every render — Potemkin behavior the audit flagged.)"""
    _seed_student_with_courses()
    response = client.get("/planner/v2-current/edit/")
    assert response.status_code == 200
    payload = json.loads(response.context["edit_payload"])
    assert payload["available"] is True
    # One synthesized "current" snapshot, NOT two fake demo versions.
    assert len(payload["history"]) == 1
    # The URL-supplied version_id stamps the snapshot.
    assert payload["active_version_id"] == "v2-current"
    assert response.context["can_undo"] is True
    assert response.context["can_redo"] is False


def test_edit_view_replays_persisted_versions(client, django_user_model) -> None:
    """With saved TimetableVersionRecord rows on file, the edit page
    rebuilds the undo stack from those rows — no Potemkin sample data."""
    from apps.planner.models import TimetableVersionRecord
    student = _seed_student_with_courses()
    TimetableVersionRecord.objects.create(
        student=student,
        version_id="saved-1",
        course_codes=["CSIE2110"],
        is_active=False,
    )
    TimetableVersionRecord.objects.create(
        student=student,
        version_id="saved-2",
        course_codes=["CSIE2110", "CSIE2120"],
        is_active=True,
    )
    response = client.get("/planner/anything/edit/")
    payload = json.loads(response.context["edit_payload"])
    assert payload["available"] is True
    assert len(payload["history"]) == 2
    assert response.context["can_undo"] is True


def test_edit_view_with_no_student_returns_unavailable_payload(client) -> None:
    response = client.get("/planner/v9/edit/")
    assert response.status_code == 200
    payload = json.loads(response.context["edit_payload"])
    assert payload == {"available": False}


# ---------------------------------------------------------------------------
# UC-10 — EmptySlotsView
# ---------------------------------------------------------------------------


def test_empty_slots_view_returns_recommendations(client) -> None:
    _seed_student_with_courses()
    teacher = TeacherRecord.objects.first()
    # Course in an empty slot for the student (Wed period 5 is unused).
    CourseRecord.objects.create(
        code="MATH1010",
        name="線性代數",
        credits=3,
        teacher=teacher,
        category="required",
        timeslots=[{"day": 3, "period": 5}],
        capacity=40,
    )
    response = client.get("/planner/empty-slots/")
    assert response.status_code == 200
    payload = json.loads(response.context["empty_slots_payload"])
    assert payload["available"] is True
    # 5 days * 15 periods (1..10 + A..E → 1..15) = 75 total slots;
    # student occupies 3, so 72 empty. Pre-fix _PERIODS was range(1, 8)
    # which dropped UC-10 recommendations for the afternoon/evening.
    assert response.context["empty_slot_count"] == 72
    rec_codes = [r["code"] for r in response.context["recommendations"]]
    assert "MATH1010" in rec_codes


def test_empty_slots_view_with_no_student_returns_unavailable_payload(client) -> None:
    response = client.get("/planner/empty-slots/")
    assert response.status_code == 200
    payload = json.loads(response.context["empty_slots_payload"])
    assert payload == {"available": False}


# ---------------------------------------------------------------------------
# UC-14 — SimulateView
# ---------------------------------------------------------------------------


def test_simulate_view_reports_per_course_probability(client) -> None:
    _seed_student_with_courses()
    response = client.get("/planner/simulate/")
    assert response.status_code == 200
    payload = json.loads(response.context["simulate_payload"])
    assert payload["available"] is True
    # Two enrolled courses → two reports.
    assert response.context["report_count"] == 2
    codes = [row["course_code"] for row in response.context["report_rows"]]
    assert set(codes) == {"CSIE2110", "CSIE2120"}
    # Each row has a verdict (capacity 40 / 50 vs 1 applicant each → safe).
    for row in response.context["report_rows"]:
        assert row["verdict"] in {"safe", "competitive", "long-shot", "no-data"}


def test_simulate_view_accepts_explicit_course_codes(client) -> None:
    _seed_student_with_courses()
    response = client.get("/planner/simulate/?course=CSIE2110")
    assert response.status_code == 200
    rows = response.context["report_rows"]
    assert len(rows) == 1
    assert rows[0]["course_code"] == "CSIE2110"
