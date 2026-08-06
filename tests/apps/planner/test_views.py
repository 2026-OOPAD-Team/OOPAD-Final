"""Smoke tests for Group B+D+F views.

Cover the 4 UCs whose views were wired up to domain logic in this PR:
UC-3 PlannerView, UC-5 EditView, UC-10 EmptySlotsView, UC-14 SimulateView.

Each test confirms the view renders 200 and exposes the expected JSON
payload key so the React front-end has a stable contract to consume.
"""
from __future__ import annotations

import json

import pytest

from apps.core import semester as current_semester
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
        semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course_b,
        semester=current_semester.CODE,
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


def test_planner_view_does_not_autofill_candidate_pool(client) -> None:
    """The candidate pool only holds user-added courses (?slot= deep
    links from 批次加入 / 可行性頁). Recommendation belongs to UC-10's
    空堂推薦 page — the removed default seeding surfaced whatever sorted
    first by course code, which read as a broken recommender on the
    real catalog."""
    _seed_student_with_courses()
    teacher = TeacherRecord.objects.first()
    # An untaken elective exists, but must NOT appear as a candidate.
    CourseRecord.objects.create(
        code="GEAI1001", name="藝術與生活", credits=2, teacher=teacher,
        category="ge", timeslots=[{"day": 3, "period": 5}], capacity=30,
    )
    response = client.get("/planner/")
    payload = json.loads(response.context["planner_payload"])
    assert payload["candidate_buckets"] == []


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
    # Bucket shape: {id, label, candidates: [course_code, ...], picked}. The
    # deep link now lands as a real named group (label "wed5"), keyed by an
    # opaque group id rather than the raw "wed5" bucket string.
    matching = [b for b in payload["candidate_buckets"] if b["label"] == "wed5"]
    assert matching, "expected deep-link course to land in a named group"
    assert "GEAI1001" in matching[0]["candidates"]
    assert matching[0]["id"] != "wed5"
    # The group is exposed in candidate_groups too, so the React pool can
    # rename it / target it with a move.
    assert any(
        g["name"] == "wed5" for g in payload["candidate_groups"]
    )
    # 2 versions: one with the candidate, one without.
    assert response.context["version_count"] == 2


def test_planner_payload_exposes_empty_groups_via_candidate_groups(client) -> None:
    """An empty candidate group (no courses) is absent from
    candidate_buckets — a codeless group contributes no bucket — but must
    still appear in candidate_groups, so the React pool can render it as
    an empty, renamable, move-target column on first load."""
    from apps.planner.models import CandidatePoolRecord

    student = _seed_student_with_courses()
    CandidatePoolRecord.objects.create(
        student=student,
        entries=[],
        groups=[
            {"id": "g1", "name": "替代方案", "order": 0},
            {"id": "g2", "name": "", "order": 1},
        ],
    )
    response = client.get("/planner/")
    assert response.status_code == 200
    payload = json.loads(response.context["planner_payload"])
    # Full group list carries BOTH groups, in order, including the empty one.
    assert [g["id"] for g in payload["candidate_groups"]] == ["g1", "g2"]
    # Neither group holds a course, so no buckets are emitted.
    assert {b["id"] for b in payload["candidate_buckets"]} == set()


# ---------------------------------------------------------------------------
# UC-4 — CompareView
# ---------------------------------------------------------------------------


def test_compare_view_with_no_student_returns_unavailable_payload(client) -> None:
    response = client.get("/planner/compare/")
    assert response.status_code == 200
    payload = json.loads(response.context["compare_payload"])
    assert payload["available"] is False
    assert payload["plans"] == []


def test_compare_view_returns_empty_plans_when_no_saved_versions(client) -> None:
    """A logged-in student with no saved TimetableVersionRecord rows gets
    an honest empty payload: ``plans`` is empty while ``available`` stays
    True so the React side renders an empty-state card. (Pre-fix the
    view synthesized three 示意 demo plans from the enrollment plus an
    elective pool so the page was never empty — Potemkin behavior.)"""
    _seed_student_with_courses()
    response = client.get("/planner/compare/")
    assert response.status_code == 200
    payload = json.loads(response.context["compare_payload"])
    assert payload["available"] is True
    assert payload["plans"] == []
    # No trace of the old synthesized demo plans anywhere in the page.
    assert "示意方案" not in response.content.decode("utf-8")


def test_compare_view_with_saved_versions_returns_real_plans(client) -> None:
    """Saved TimetableVersionRecord rows become the compared plans, each
    carrying the summary block the React CompareApp consumes."""
    from apps.planner.models import TimetableVersionRecord

    student = _seed_student_with_courses()
    TimetableVersionRecord.objects.create(
        student=student,
        version_id="v1",
        course_codes=["CSIE2110", "CSIE2120"],
        is_active=True,
    )
    TimetableVersionRecord.objects.create(
        student=student,
        version_id="v2",
        course_codes=["CSIE2110"],
        is_active=False,
    )
    response = client.get("/planner/compare/")
    assert response.status_code == 200
    payload = json.loads(response.context["compare_payload"])
    assert payload["available"] is True
    plans = payload["plans"]
    assert len(plans) == 2
    assert {p["id"] for p in plans} == {"v1", "v2"}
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


def test_compare_view_attaches_graduation_impact(client) -> None:
    """UC-4 spec dimension (d): each compared plan carries 各身分別畢業缺額
    plus a 延畢 risk flag, computed through SimpleGraduationTracker."""
    from apps.graduation.models import (
        GraduationRequirementRecord,
        RequirementRuleRecord,
        StudentCreditBucketRecord,
        StudentIdentityRecord,
    )
    from apps.planner.models import TimetableVersionRecord

    student = _seed_student_with_courses()
    TimetableVersionRecord.objects.create(
        student=student,
        version_id="v1",
        course_codes=["CSIE2110", "CSIE2120"],
        is_active=True,
    )
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="CSIE-MAJOR", name="資工主修", academic_year=113,
        total_required_credits=9,
    )
    RequirementRuleRecord.objects.create(
        requirement=requirement, name="系必修", code_prefix="CSIE", min_credits=9,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)
    StudentCreditBucketRecord.objects.create(
        student=student, code_prefix="CSIE", earned_credits=3,
    )

    response = client.get("/planner/compare/")
    payload = json.loads(response.context["compare_payload"])
    assert payload["plans"]
    for plan in payload["plans"]:
        summary = plan["summary"]
        assert summary["grad_available"] is True
        assert "資工主修" in summary["deficits"]
        assert "資工主修" in summary["deficit_delta"]
        assert isinstance(summary["delay_risk"], bool)


def test_compare_view_grad_impact_unavailable_without_identities(client) -> None:
    """A student with no joined identities must degrade gracefully:
    grad_available False, page still 200."""
    from apps.planner.models import TimetableVersionRecord

    student = _seed_student_with_courses()
    TimetableVersionRecord.objects.create(
        student=student,
        version_id="v1",
        course_codes=["CSIE2110", "CSIE2120"],
        is_active=True,
    )
    response = client.get("/planner/compare/")
    assert response.status_code == 200
    payload = json.loads(response.context["compare_payload"])
    assert payload["plans"]
    for plan in payload["plans"]:
        assert plan["summary"]["grad_available"] is False
        assert plan["summary"]["deficits"] == {}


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
    # A 1-step history has nothing to undo to — the stepper needs at
    # least two snapshots before Undo becomes meaningful.
    assert response.context["can_undo"] is False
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
    # Stepper contract: every history entry carries its full snapshot and
    # the payload ships a catalog slice covering all referenced codes.
    assert all("course_codes" in h for h in payload["history"])
    assert "CSIE2110" in payload["courses_by_code"]


def _seed_third_course() -> CourseRecord:
    """A 2-credit extra course so the three saved versions seeded below
    have three DISTINCT credit totals (3 / 6 / 8)."""
    return CourseRecord.objects.create(
        code="CSIE2130",
        name="計算機組織",
        credits=2,
        teacher=TeacherRecord.objects.first(),
        category="elective",
        timeslots=[{"day": 3, "period": 3}],
        capacity=30,
    )


def _seed_saved_versions(student: StudentRecord) -> None:
    """Seed v1 < v2 < v3 with strictly increasing ``updated_at``.

    ``updated_at`` is ``auto_now``, so the timestamps are stamped after
    the fact via ``.update()`` — otherwise the newest-first
    ``Meta.ordering`` the view depends on would rely on same-request
    microsecond gaps.
    """
    from datetime import timedelta

    from django.utils import timezone

    from apps.planner.models import TimetableVersionRecord

    versions = [
        ("v1", ["CSIE2110"]),
        ("v2", ["CSIE2110", "CSIE2120"]),
        ("v3", ["CSIE2110", "CSIE2120", "CSIE2130"]),
    ]
    base = timezone.now() - timedelta(days=10)
    for offset, (version_id, codes) in enumerate(versions):
        record = TimetableVersionRecord.objects.create(
            student=student,
            version_id=version_id,
            course_codes=codes,
            is_active=version_id == "v3",
        )
        TimetableVersionRecord.objects.filter(pk=record.pk).update(
            updated_at=base + timedelta(days=offset),
        )


def test_edit_view_renders_the_version_the_url_asks_for(client) -> None:
    """The URL's ``version_id`` must drive the grid, the credit total and
    the timeline.

    Repro for the 我的課表 report: every saved-version card links to
    ``/planner/<version_id>/edit/``, but the view read
    ``persisted_versions[-1]`` out of a newest-first queryset, so
    clicking v3 rendered v1's courses and v1's credits.
    """
    student = _seed_student_with_courses()
    _seed_third_course()
    _seed_saved_versions(student)

    response = client.get("/planner/v3/edit/")
    assert response.status_code == 200
    payload = json.loads(response.context["edit_payload"])

    assert payload["active_version_id"] == "v3"
    assert {c["code"] for c in payload["active_courses"]} == {
        "CSIE2110", "CSIE2120", "CSIE2130",
    }
    assert payload["total_credits"] == 8
    # Timeline reads forward in time, one row per replayed version.
    assert [h["course_codes"] for h in payload["history"]] == [
        ["CSIE2110"],
        ["CSIE2110", "CSIE2120"],
        ["CSIE2110", "CSIE2120", "CSIE2130"],
    ]
    # 目前 lands on the requested version, not on a neighbouring state.
    assert [h["is_current"] for h in payload["history"]] == [False, False, True]
    assert payload["history"][-1]["active_version_id"] == "v3"


def test_edit_view_renders_an_older_version_when_asked(client) -> None:
    """Asking for a middle version replays history up to that version."""
    student = _seed_student_with_courses()
    _seed_third_course()
    _seed_saved_versions(student)

    response = client.get("/planner/v2/edit/")
    payload = json.loads(response.context["edit_payload"])

    assert payload["active_version_id"] == "v2"
    assert {c["code"] for c in payload["active_courses"]} == {
        "CSIE2110", "CSIE2120",
    }
    assert payload["total_credits"] == 6
    assert len(payload["history"]) == 2
    assert payload["history"][-1]["is_current"] is True
    assert payload["history"][-1]["active_version_id"] == "v2"


def test_edit_view_falls_back_to_newest_version_for_unknown_id(client) -> None:
    """A stale / renamed ``version_id`` falls back to the NEWEST saved
    version — never to the oldest draft."""
    student = _seed_student_with_courses()
    _seed_third_course()
    _seed_saved_versions(student)

    response = client.get("/planner/no-such-version/edit/")
    payload = json.loads(response.context["edit_payload"])

    assert payload["active_version_id"] == "v3"
    assert payload["version_id"] == "v3"
    assert response.context["version_id"] == "v3"
    assert payload["total_credits"] == 8


def test_edit_view_with_no_student_returns_unavailable_payload(client) -> None:
    response = client.get("/planner/v9/edit/")
    assert response.status_code == 200
    payload = json.loads(response.context["edit_payload"])
    assert payload == {"available": False}


# ---------------------------------------------------------------------------
# UC-10 — EmptySlotsView
# ---------------------------------------------------------------------------


def _join_structure_with_courses(student, courses: list[tuple[str, bool]]):
    """Attach a 課程架構-style identity linking ``courses`` (code, required)."""
    from apps.graduation.models import (
        GraduationRequirementRecord,
        RequirementCourseRecord,
        RequirementRuleRecord,
        StudentIdentityRecord,
    )
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-115", name="資訊工程學系課程架構(115)",
        academic_year=115, total_required_credits=128,
    )
    rule = RequirementRuleRecord.objects.create(
        requirement=requirement, name="系必修課程",
        code_prefix="CSU", min_credits=15,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)
    for code, is_required in courses:
        RequirementCourseRecord.objects.create(
            rule=rule,
            course=CourseRecord.objects.get(code=code),
            is_required=is_required,
        )


def test_empty_slots_view_recommends_from_identity_links_and_ge(client) -> None:
    """UC-10 candidates come from the joined identities' 課程架構 links
    (required gaps first) plus GE filler — not a full-catalog scan."""
    student = _seed_student_with_courses()
    teacher = TeacherRecord.objects.first()
    # Identity-linked required course fitting a free slot (Wed 5).
    CourseRecord.objects.create(
        code="CSU0029", name="計算機結構", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 3, "period": 5}], capacity=40,
    )
    # GE filler fitting a free slot.
    CourseRecord.objects.create(
        code="01UG003", name="西洋古典音樂", credits=2, teacher=teacher,
        category="ge", timeslots=[{"day": 4, "period": 8}], capacity=60,
    )
    # Unlinked, non-GE course in a free slot — must NOT appear.
    CourseRecord.objects.create(
        code="MATH1010", name="線性代數", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 3, "period": 6}], capacity=40,
    )
    _join_structure_with_courses(student, [("CSU0029", True)])

    response = client.get("/planner/empty-slots/")
    assert response.status_code == 200
    payload = json.loads(response.context["empty_slots_payload"])
    assert payload["available"] is True
    # 5 days * 15 periods (1..10 + A..E → 1..15) = 75 total slots;
    # student occupies 3, so 72 empty. Pre-fix _PERIODS was range(1, 8)
    # which dropped UC-10 recommendations for the afternoon/evening.
    assert response.context["empty_slot_count"] == 72
    rec_codes = [r["code"] for r in response.context["recommendations"]]
    # Identity required gap ranks before the GE filler.
    assert rec_codes.index("CSU0029") < rec_codes.index("01UG003")
    assert "MATH1010" not in rec_codes


def test_empty_slots_view_excludes_half_conflicting_courses(client) -> None:
    """A linked course with one meeting on an occupied period would
    conflict with the schedule — it must not be recommended."""
    student = _seed_student_with_courses()
    teacher = TeacherRecord.objects.first()
    # Mon 3 is occupied by 資料結構 (CSIE2110); Wed 5 is free. One
    # meeting clashes → the whole course is out.
    CourseRecord.objects.create(
        code="CSU0033", name="作業系統", credits=3, teacher=teacher,
        category="required",
        timeslots=[{"day": 1, "period": 3}, {"day": 3, "period": 5}],
        capacity=40,
    )
    _join_structure_with_courses(student, [("CSU0033", True)])
    response = client.get("/planner/empty-slots/")
    rec_codes = [r["code"] for r in response.context["recommendations"]]
    assert "CSU0033" not in rec_codes


def test_empty_slots_view_excludes_taken_courses(client) -> None:
    from apps.core.models import StudentCourseEnrollmentRecord

    student = _seed_student_with_courses()
    teacher = TeacherRecord.objects.first()
    ge = CourseRecord.objects.create(
        code="01UG004", name="音樂鑑賞", credits=2, teacher=teacher,
        category="ge", timeslots=[{"day": 2, "period": 8}], capacity=60,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=ge, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
    )
    response = client.get("/planner/empty-slots/")
    rec_codes = [r["code"] for r in response.context["recommendations"]]
    assert "01UG004" not in rec_codes


def test_empty_slots_view_with_no_student_returns_unavailable_payload(client) -> None:
    response = client.get("/planner/empty-slots/")
    assert response.status_code == 200
    payload = json.loads(response.context["empty_slots_payload"])
    assert payload == {"available": False}


def test_empty_slots_recommendation_rank_excludes_hidden_reviews(client) -> None:
    """UC-10 ranks recommendations by real review averages. A moderated
    (is_hidden=True) review must not count toward that average, so a
    down-ranked course cannot be pushed up the list by hidden ratings.

    XHIGH ranks visible-4.0 above hidden-inflated (visible 3 + two hidden
    5 = 4.33 if the hidden rows leak in, 3.0 once excluded)."""
    from apps.reviews.models import ReviewRecord

    student = _seed_student_with_courses()
    teacher = TeacherRecord.objects.first()
    # Two identity-linked required gaps, both fitting free Wed slots.
    high = CourseRecord.objects.create(
        code="CSU0100", name="離散數學", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 3, "period": 5}], capacity=40,
    )
    low = CourseRecord.objects.create(
        code="CSU0200", name="數位邏輯", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 3, "period": 6}], capacity=40,
    )
    _join_structure_with_courses(student, [("CSU0100", True), ("CSU0200", True)])

    def _rev(course, rating, hidden):
        ReviewRecord.objects.create(
            course=course, author=student, semester="113-1", rating=rating,
            body="x", teaching_quality=rating, content_depth=rating,
            workload=rating, grading_sweetness=rating, is_hidden=hidden,
        )

    # CSU0100: visible avg 4.0.
    _rev(high, 4, False)
    # CSU0200: visible 3.0; hidden 5s would inflate to 4.33 if they leak.
    _rev(low, 3, False)
    _rev(low, 5, True)
    _rev(low, 5, True)

    response = client.get("/planner/empty-slots/")
    rec_codes = [r["code"] for r in response.context["recommendations"]]
    # With hidden rows excluded, CSU0100 (4.0) outranks CSU0200 (3.0).
    assert rec_codes.index("CSU0100") < rec_codes.index("CSU0200")


def test_empty_slots_view_exposes_full_period_labels_and_semester(client) -> None:
    """The grid renders rows for 1..10 + A..E (15 periods total), and
    the heading reflects the active term rather than a hardcoded
    "113-1". Pre-fix the template capped the grid at 9 rows and the
    semester label was a literal string in the template — neither
    derived from the view."""
    _seed_student_with_courses()
    response = client.get("/planner/empty-slots/")
    assert response.status_code == 200
    # Server-side context exposes the full label list so the template
    # (and any non-JS render path) can iterate them.
    labels = response.context["period_labels"]
    assert labels == [
        "1", "2", "3", "4", "5", "6", "7", "8", "9", "10",
        "A", "B", "C", "D", "E",
    ]
    semester_label = response.context["semester_label"]
    # The label is a non-empty short-form string (e.g. "114-2"). Pinning
    # the exact value here would chain this test to the active-term
    # constant; instead assert it's clearly NOT the stale literal that
    # used to live in the template.
    assert semester_label
    assert semester_label != "113-1"
    # The JSON payload exposes the same labels for the React grid loop.
    payload = json.loads(response.context["empty_slots_payload"])
    assert payload["period_labels"] == labels


def test_empty_slots_recommendations_carry_reason_string(client) -> None:
    """Each UC-10 recommendation card needs a one-line "why" string so the
    user can tell whether the card is a graduation lever, a sweet
    elective, or just an empty-slot fit. Required courses get the
    "主修必修" tag; high-A+ electives get the "歷史 A+ 率高" tag."""
    student = _seed_student_with_courses()
    teacher = TeacherRecord.objects.first()
    # Identity-linked required course in an empty slot → expect "主修必修".
    CourseRecord.objects.create(
        code="CSU0029",
        name="計算機結構",
        credits=3,
        teacher=teacher,
        category="required",
        timeslots=[{"day": 3, "period": 5}],
        capacity=40,
    )
    _join_structure_with_courses(student, [("CSU0029", True)])

    response = client.get("/planner/empty-slots/")
    assert response.status_code == 200
    recs = response.context["recommendations"]
    assert recs, "expected at least one recommendation row"
    by_code = {r["code"]: r for r in recs}
    for r in recs:
        assert r.get("reason"), f"row {r['code']} missing reason"
        assert r["reason"] in {
            "主修必修", "歷史 A+ 率高", "符合空堂時段",
        } or r["reason"].startswith("補 "), (
            f"unexpected reason: {r['reason']}"
        )
    if "MATH1010" in by_code:
        assert by_code["MATH1010"]["reason"] == "主修必修"


def test_empty_slots_view_payload_lists_occupied_cells(client) -> None:
    """The grid should not be limited to empty cells — occupied slots
    from the student's current enrollment need to surface so periods
    A-B taken by 環境永續發展 (or any equivalent course) are visible."""
    student = _seed_student_with_courses()
    teacher = TeacherRecord.objects.first()
    # Period 11 in the domain numbering = "A". Stick a course there so
    # the test exercises the A-E half of the grid specifically.
    sustainability = CourseRecord.objects.create(
        code="GE0001",
        name="環境永續發展",
        credits=2,
        teacher=teacher,
        category="ge",
        timeslots=[{"day": 1, "period": 11}, {"day": 1, "period": 12}],
        capacity=80,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=sustainability,
        semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    response = client.get("/planner/empty-slots/")
    payload = json.loads(response.context["empty_slots_payload"])
    occupied = payload["occupied_slots"]
    occupied_keys = {(s["day"], s["period"]) for s in occupied}
    assert (1, 11) in occupied_keys
    assert (1, 12) in occupied_keys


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


def test_simulate_view_includes_credits_per_row(client) -> None:
    """Every report row exposes the real CourseRecord.credits value so
    the 學分 column can render numbers instead of a placeholder dash."""
    _seed_student_with_courses()
    response = client.get("/planner/simulate/")
    payload = json.loads(response.context["simulate_payload"])
    rows = payload["reports"]
    credits_by_code = {row["course_code"]: row["credits"] for row in rows}
    # _seed_student_with_courses creates 2110 + 2120 each at 3 credits.
    assert credits_by_code["CSIE2110"] == 3
    assert credits_by_code["CSIE2120"] == 3


# ---------------------------------------------------------------------------
# F07-2 — simulated probability must not self-feed from the viewer's own
# enrollment / direct 選課 action
# ---------------------------------------------------------------------------


def test_simulate_probability_unaffected_by_own_direct_enroll(client) -> None:
    """F07-2: a student directly 選課-ing a course must not change the
    simulated 中籤率 shown for that course. The applicant denominator is the
    other students' PLANNED demand, never the viewer's own row."""
    from django.contrib.auth.models import User

    from apps.core import semester as current_semester

    teacher = TeacherRecord.objects.create(
        name="林教授", email="sim@ntnu.edu.tw", department="CSIE", title="教授",
    )
    course = CourseRecord.objects.create(
        code="CSIE5000", name="熱門課", credits=3, teacher=teacher,
        category="elective", timeslots=[{"day": 3, "period": 5}], capacity=1,
    )
    # Three OTHER students plan the course → a stable demand of 3.
    for i in range(3):
        peer = StudentRecord.objects.create(
            student_id=f"peer{i}", name="別人", department="CSIE", grade=2,
        )
        StudentCourseEnrollmentRecord.objects.create(
            student=peer, course=course, semester=current_semester.CODE,
            status=StudentCourseEnrollmentRecord.Status.PLANNED,
        )
    # The acting student (logged in) has no row for the course yet.
    student = StudentRecord.objects.create(
        student_id="me001", name="我", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username="me001", password="x")
    client.force_login(user)

    before = client.get("/planner/simulate/?course=CSIE5000")
    row_before = before.context["report_rows"][0]
    # Denominator reflects the 3 other competitors, not the viewer.
    assert row_before["sample_size"] == 3
    prob_before = row_before["probability"]

    # The student directly 選課 — writes an ENROLLED current-term row.
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    after = client.get("/planner/simulate/?course=CSIE5000")
    row_after = after.context["report_rows"][0]

    # The viewer's own ENROLLED row neither inflates the denominator nor
    # changes the probability shown for that course.
    assert row_after["sample_size"] == 3
    assert row_after["probability"] == prob_before


def test_enrollment_simulator_counts_planned_excluding_self(client) -> None:
    """F07-2 at the services layer: applicant demand is PLANNED rows only
    (ENROLLED = 已選上, never an applicant) and excludes the requesting
    student's own rows, so neither a direct 選課 nor the viewer's own plan
    inflates the denominator."""
    from apps.core import semester as current_semester
    from apps.planner.services import enrollment_simulator

    teacher = TeacherRecord.objects.create(
        name="林教授", email="sim2@ntnu.edu.tw", department="CSIE", title="教授",
    )
    course = CourseRecord.objects.create(
        code="CSIE5100", name="人氣課", credits=3, teacher=teacher,
        category="elective", timeslots=[{"day": 3, "period": 5}], capacity=50,
    )
    applicant = StudentRecord.objects.create(
        student_id="appl1", name="申請人", department="CSIE", grade=2,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=applicant, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )
    got_in = StudentRecord.objects.create(
        student_id="got1", name="已選上", department="CSIE", grade=2,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=got_in, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    viewer = StudentRecord.objects.create(
        student_id="view1", name="使用者", department="CSIE", grade=2,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=viewer, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )

    simulator = enrollment_simulator(
        course_codes=["CSIE5100"], exclude_student=viewer,
    )
    reports = simulator.simulate(["CSIE5100"])
    # Only the OTHER PLANNED applicant counts: the ENROLLED row is 已選上
    # (not an applicant) and the viewer's own PLANNED row is excluded.
    assert reports[0].sample_size == 1


@pytest.mark.django_db
def test_enrollment_simulator_ignores_other_semester_planned(client) -> None:
    """F07-2 boundary: only the current term's PLANNED pool competes for
    this term's seats; a stale PLANNED row from a past semester must not
    inflate the applicant demand."""
    from apps.core import semester as current_semester
    from apps.planner.services import enrollment_simulator

    teacher = TeacherRecord.objects.create(
        name="陳教授", email="sim3@ntnu.edu.tw", department="CSIE", title="教授",
    )
    course = CourseRecord.objects.create(
        code="CSIE5200", name="跨期課", credits=3, teacher=teacher,
        category="elective", timeslots=[{"day": 4, "period": 2}], capacity=50,
    )
    current_applicant = StudentRecord.objects.create(
        student_id="cur1", name="當期申請", department="CSIE", grade=2,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=current_applicant, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )
    past_applicant = StudentRecord.objects.create(
        student_id="past1", name="舊學期申請", department="CSIE", grade=4,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=past_applicant, course=course, semester="112-1",
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )

    reports = enrollment_simulator(course_codes=["CSIE5200"]).simulate(["CSIE5200"])
    # Only the current-term PLANNED row counts; the 112-1 row is ignored.
    assert reports[0].sample_size == 1
