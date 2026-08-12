"""P18 follow-up — "the student's active schedule" must mean THIS term.

``tests/apps/planner/test_semester_scope.py`` scoped four call sites. The
same unscoped ``student + status in (PLANNED, ENROLLED)`` query survived in
``apps.planner.services._student_with_enrollments`` and in several
open-coded copies, so every read that goes through them still mixed a
finished term into 本學期. Once the site rolls from 114-2 to 115-1 that is
not a corner case: every student's whole 114-2 timetable becomes a past
term overnight.

One student, two courses — one enrolled in the current term, one enrolled
in 112-1 — is enough to reproduce all of it:

1. Home page 本學期 stats double the credit total, double the course count
   and render the two-year-old course as a class happening this week.
2. UC-10 空堂推薦 refuses to offer a slot that is genuinely free this term.
3. The UC-5 planner page contradicts itself: ``enrolled_codes`` (scoped)
   omits the past course while ``student.enrolled_courses`` and the
   generated 可行方案 (unscoped) still carry it.
4. 批次加課 drops a course finished two years ago from the addable catalog
   (so it can never be retaken) and flags an unrelated course sharing that
   slot as 衝堂.
5. UC-1 search 不衝堂 drops a course whose only clash is a past-term row.
6. UC-16 calendar / ICS exports the past-term rows, anchored on THIS
   term's week-1 Monday.

Course-level counts (the 人數 column, the announcement recipient count)
are scoped to the current term for a different reason: they are compared
against ``CourseRecord.capacity``, and the capacity gate in
``EnrollView._eligibility_gate`` counts current-term rows only. An
all-time count renders 60/50 next to a course that still accepts
enrollments.
"""
from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core import semester as current_semester
from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)

pytestmark = pytest.mark.django_db

PAST_SEMESTER = "112-1"

# The current-term course. Monday period 3.
NOW_CODE = "SCP0001"
# Enrolled two years ago. Tuesday period 4 — the slot the bugs leak.
PAST_CODE = "SCP0002"
# Never taken. Shares Tuesday period 4 with PAST_CODE.
CLASH_CODE = "SCP0003"


def _teacher(email: str = "scope2@example.edu") -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="範圍教授", email=email, department="CSIE", title="教授",
    )


def _course(teacher, code, name, day, period, *, credits=3) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=name, credits=credits, teacher=teacher,
        category="elective", timeslots=[{"day": day, "period": period}],
        capacity=40,
    )


def _student(student_id: str = "sc100", name: str = "跨學期學生") -> StudentRecord:
    return StudentRecord.objects.create(
        student_id=student_id, name=name, department="CSIE", grade=3,
    )


def _login(client: Client, student: StudentRecord) -> None:
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)


def _row(student, course, *, semester=None, status=None):
    return StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course,
        semester=semester or current_semester.CODE,
        status=status or StudentCourseEnrollmentRecord.Status.ENROLLED,
    )


@pytest.fixture
def mixed_term_student(client) -> StudentRecord:
    """One current-term course, one 112-1 course, one untaken clash course."""
    teacher = _teacher()
    now = _course(teacher, NOW_CODE, "本學期課", 1, 3)
    past = _course(teacher, PAST_CODE, "兩年前的課", 2, 4)
    _course(teacher, CLASH_CODE, "同時段新課", 2, 4)
    student = _student()
    _login(client, student)
    _row(student, now)
    _row(student, past, semester=PAST_SEMESTER)
    return student


# ---------------------------------------------------------------------------
# 1. Home page 本學期 stats and 本週行程
# ---------------------------------------------------------------------------


def test_home_stats_count_only_the_current_term(client, mixed_term_student):
    """本學期 credits / course count must ignore a 112-1 enrollment."""
    stats = client.get(reverse("courses:home")).context["home_payload"]["stats"]

    assert stats["course_count"] == 1
    assert stats["current_credits"] == 3


def test_home_week_grid_only_shows_current_term_classes(
    client, mixed_term_student,
):
    """本週行程 must not render a course that ended two years ago."""
    payload = client.get(reverse("courses:home")).context["home_payload"]

    assert [e["course_code"] for e in payload["week_events"]] == [NOW_CODE]


# ---------------------------------------------------------------------------
# 2. UC-10 空堂推薦 — a past course must not occupy a slot
# ---------------------------------------------------------------------------


def test_empty_slots_frees_a_slot_held_only_by_a_past_course(
    client, mixed_term_student,
):
    context = client.get(reverse("planner:empty-slots")).context
    free = {(s["day"], s["period"]) for s in context["empty_slots"]}
    occupied = {(s["day"], s["period"]) for s in json.loads(
        context["empty_slots_payload"],
    )["occupied_slots"]}

    assert (2, 4) in free, "Tuesday period 4 is free this term"
    assert (1, 3) not in free, "the current-term course still occupies its slot"
    assert occupied == {(1, 3)}


# ---------------------------------------------------------------------------
# 3. UC-5 planner page must not contradict itself
# ---------------------------------------------------------------------------


def test_planner_page_agrees_with_its_own_enrolled_codes(
    client, mixed_term_student,
):
    """``student.enrolled_courses`` and 可行方案 must match ``enrolled_codes``."""
    response = client.get(reverse("planner:planner"))
    payload = json.loads(response.context["planner_payload"])

    assert payload["enrolled_codes"] == [NOW_CODE]
    assert [c.code for c in response.context["student"].enrolled_courses] == [
        NOW_CODE,
    ]
    for version in response.context["versions"]:
        assert PAST_CODE not in version["course_codes"]


# ---------------------------------------------------------------------------
# 4. 批次加課 — retakeable, and no phantom 衝堂
# ---------------------------------------------------------------------------


def test_batch_add_keeps_a_past_course_addable(client, mixed_term_student):
    """A course finished in 112-1 must still be retakeable this term."""
    rows = client.get(reverse("planner:batch-add")).context["rows"]
    codes = [row["code"] for row in rows]

    assert PAST_CODE in codes
    assert NOW_CODE not in codes


def test_batch_add_does_not_flag_a_past_course_as_a_clash(
    client, mixed_term_student,
):
    rows = {r["code"]: r for r in client.get(
        reverse("planner:batch-add"),
    ).context["rows"]}

    assert rows[CLASH_CODE]["is_conflict"] is False


# ---------------------------------------------------------------------------
# 5. UC-1 search 不衝堂
# ---------------------------------------------------------------------------


def test_search_no_conflict_keeps_a_course_that_only_clashes_with_the_past(
    client, mixed_term_student,
):
    response = client.get(reverse("courses:search"), {"no_conflict": "1"})
    codes = {c.code for c in response.context["results"]}

    assert CLASH_CODE in codes
    # A genuine current-term clash is still filtered out.
    assert NOW_CODE not in codes


# ---------------------------------------------------------------------------
# 6. UC-16 calendar / ICS export
# ---------------------------------------------------------------------------


def test_calendar_lists_only_current_term_courses(client, mixed_term_student):
    context = client.get(reverse("personalization:calendar")).context

    assert list(context["version"].course_codes) == [NOW_CODE]
    assert context["course_count"] == 1


def test_ics_export_excludes_past_term_courses(client, mixed_term_student):
    """Exported events are anchored on THIS term, so only its rows belong."""
    body = client.post(
        reverse("personalization:calendar"), {"adapter": "ics"},
    ).content.decode()

    assert "本學期課" in body
    assert "兩年前的課" not in body


# ---------------------------------------------------------------------------
# 7. Course-level counts — 人數 column and announcement recipients
# ---------------------------------------------------------------------------


def test_enrolled_column_counts_only_this_term(client):
    """人數 is compared against capacity, which the enroll gate scopes."""
    teacher = _teacher()
    course = _course(teacher, CLASH_CODE, "同時段新課", 2, 4)
    viewer = _student()
    _login(client, viewer)
    _row(_student("sc101", "本學期同學"), course)
    _row(_student("sc102", "兩年前同學"), course, semester=PAST_SEMESTER)

    rows = {r["code"]: r for r in client.get(
        reverse("planner:batch-add"),
    ).context["rows"]}

    assert rows[CLASH_CODE]["enrolled"] == 1


def test_syllabus_recipient_count_only_this_term(client):
    """公告 reaches the students on the course NOW, not its alumni."""
    teacher = _teacher("syllabus-scope@example.edu")
    course = _course(teacher, CLASH_CODE, "同時段新課", 2, 4)
    _row(_student("sc101", "本學期同學"), course)
    _row(_student("sc102", "兩年前同學"), course, semester=PAST_SEMESTER)
    client.force_login(
        User.objects.create_user(
            username=teacher.email, email=teacher.email, password="pw",
        ),
    )

    response = client.get(
        reverse("teacher:syllabus", kwargs={"course_code": course.code}),
    )

    assert response.context["enrolled_count"] == 1
