"""歷年學期 must not go blank the morning after a term rollover.

``MySchedulesView`` builds 當前課表 from current-term PLANNED/ENROLLED
rows (P18 scoping) and used to build the 歷年學期 panel from COMPLETED
rows alone. Between those two sets sits the whole population of a term
that has just ended: rows still stamped ENROLLED under last term's code.
They dropped off the grid, correctly, and appeared nowhere else, so the
page rendered an empty timetable AND 尚無歷史學期紀錄 for a student whose
rows were all still in the database.

``close_term`` settles those rows, but the panel must be honest before
the operator runs it and whatever the operator does. So the panel reads
every row of every past term, and labels what it found instead of
silently counting only the rows that happen to be COMPLETED.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core import semester as current_semester
from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
)

pytestmark = pytest.mark.django_db

Status = StudentCourseEnrollmentRecord.Status

PAST_TERM = "113-2"
OLDER_TERM = "99-1"  # sorts AFTER 113-2 as a string, before it as a term


def _course(code: str, credits: int = 3) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=code, credits=credits, category="elective", timeslots=[],
    )


def _student_logged_in(client: Client) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="hist01", name="歷年學生", department="CSIE", grade=4,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def _row(student, course, *, semester=PAST_TERM, status=Status.ENROLLED):
    return StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester=semester, status=status,
    )


def _history(client: Client) -> list[dict]:
    return client.get(reverse("planner:my-schedules")).context["past_semesters"]


def test_history_lists_a_past_term_row_close_term_has_not_processed_yet(client):
    """The exact rehearsal failure: still-ENROLLED rows in a finished term."""
    student = _student_logged_in(client)
    _row(student, _course("CSU0013"))

    history = _history(client)

    assert [row["semester"] for row in history] == [PAST_TERM]
    assert history[0]["count"] == 1
    assert history[0]["credits"] == 3
    # Not yet settled by close_term, and the panel says so rather than
    # presenting the course as finished.
    assert history[0]["pending"] == 1


def test_history_still_lists_completed_rows(client):
    student = _student_logged_in(client)
    _row(student, _course("CSU0013"), status=Status.COMPLETED)

    history = _history(client)

    assert history[0]["count"] == 1
    assert history[0]["credits"] == 3
    assert history[0]["pending"] == 0


def test_history_does_not_credit_dropped_or_planned_rows(client):
    student = _student_logged_in(client)
    _row(student, _course("CSU0040"), status=Status.DROPPED)
    _row(student, _course("CSU0031"), status=Status.PLANNED)

    history = _history(client)

    assert [row["semester"] for row in history] == [PAST_TERM]
    assert history[0]["count"] == 0
    assert history[0]["credits"] == 0
    assert history[0]["dropped"] == 1
    assert history[0]["planned"] == 1


def test_history_excludes_the_current_term(client):
    student = _student_logged_in(client)
    _row(student, _course("CSU0018"), semester=current_semester.CODE)

    assert _history(client) == []


def test_history_is_ordered_newest_term_first(client):
    student = _student_logged_in(client)
    _row(student, _course("CSU0013"), semester=PAST_TERM)
    _row(student, _course("CSU0014"), semester=OLDER_TERM)

    assert [row["semester"] for row in _history(client)] == [
        PAST_TERM, OLDER_TERM,
    ]


def test_history_panel_renders_the_pending_row(client):
    student = _student_logged_in(client)
    _row(student, _course("CSU0013"))

    html = client.get(reverse("planner:my-schedules")).content.decode()

    assert "尚無歷史學期紀錄" not in html
    assert PAST_TERM in html
