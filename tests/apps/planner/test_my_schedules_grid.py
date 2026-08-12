"""P17: the 當前課表 card must render the weekly grid the view computes.

``MySchedulesView`` builds ``grid_cells`` / ``grid_days`` / ``grid_periods``
/ ``period_labels`` and ``_grid_cells_from_courses`` says it exists "to
render the big timetable server-side", but ``my_schedules.html`` referenced
none of them: with courses on the schedule the 當前課表 card body was empty
(heading + stats line + 編輯課表 button only). This is also where
``ApplyVersionView`` lands after 套用到課表, so a student who just applied a
plan saw a blank card titled 當前課表. There is no ``my_schedules_m.html``,
so phones render the same template.

The assertions below pin the rendered card, not the context: a context key
nobody reads is exactly the defect.
"""
from __future__ import annotations

import re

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


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授", email="grid@example.edu", department="CSIE", title="教授",
    )


def _course(teacher, code: str, name: str, *, timeslots) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code,
        name=name,
        credits=3,
        teacher=teacher,
        category="elective",
        timeslots=timeslots,
        capacity=40,
    )


def _student_logged_in(client: Client, sid: str = "grid01") -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id=sid, name="課表學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def _enroll(student: StudentRecord, course: CourseRecord) -> None:
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course,
        semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )


def _current_schedule_card(html: str) -> str:
    """Slice out the 當前課表 <section> so the 已加入課程 table can't answer."""
    start = html.index("當前課表")
    end = html.index("</section>", start)
    return html[start:end]


def _cell_body(card: str, day: int, period: int) -> str:
    """Inner markup of the grid block occupying ``(day, period)``, or ""."""
    match = re.search(
        rf'data-slot="{day}-{period}"[^>]*>(.*?)</div>', card, re.S,
    )
    return match.group(1) if match else ""


def test_current_schedule_card_renders_the_weekly_grid(client):
    """A student with courses sees the timetable, not an empty card."""
    student = _student_logged_in(client)
    course = _course(
        _teacher(), "CSU0018", "演算法", timeslots=[{"day": 1, "period": 3}],
    )
    _enroll(student, course)

    response = client.get(reverse("planner:my-schedules"))
    assert response.status_code == 200
    card = _current_schedule_card(response.content.decode())

    # Day header row (Mon-Fri) and every NTNU period row (1-10 + A-E).
    for day_label in ("週一", "週二", "週三", "週四", "週五"):
        assert day_label in card, f"grid is missing the {day_label} column"
    for period_label in [str(n) for n in range(1, 11)] + list("ABCDE"):
        assert (
            f'class="gs-cell gs-head">{period_label}<' in card
        ), f"grid is missing the period {period_label} row"

    # The course renders in ITS cell, not merely somewhere on the page.
    assert "演算法" in _cell_body(card, day=1, period=3)
    assert "演算法" not in _cell_body(card, day=2, period=3)


def test_grid_cell_shows_both_courses_when_they_clash(client):
    """The conflict marking ``grid_cells`` carries must survive the render."""
    student = _student_logged_in(client)
    teacher = _teacher()
    first = _course(
        teacher, "CSU0018", "演算法", timeslots=[{"day": 2, "period": 5}],
    )
    second = _course(
        teacher, "CSU0013", "資料結構", timeslots=[{"day": 2, "period": 5}],
    )
    _enroll(student, first)
    _enroll(student, second)

    response = client.get(reverse("planner:my-schedules"))
    card = _current_schedule_card(response.content.decode())

    cell = _cell_body(card, day=2, period=5)
    assert "衝堂" in cell, "clashing cell is not flagged in the grid"
    # Both colliding courses must be named — a cell that silently shows one
    # of them hides the clash the stats line already counts.
    assert "演算法" in cell
    assert "資料結構" in cell


def test_grid_scrolls_horizontally_instead_of_crushing_on_phones(client):
    """No my_schedules_m.html exists, so the phone render is this one."""
    student = _student_logged_in(client)
    course = _course(
        _teacher(), "CSU0018", "演算法", timeslots=[{"day": 1, "period": 3}],
    )
    _enroll(student, course)

    html = client.get(reverse("planner:my-schedules")).content.decode()
    card = _current_schedule_card(html)
    assert "gs-scroll" in card, "grid has no horizontal-scroll wrapper"
    assert "max-width: 767px" in html, "grid has no phone min-width rule"


def test_empty_schedule_keeps_the_empty_state_and_no_grid(client):
    """Zero courses still shows the 先到課程搜尋 hint rather than a bare grid."""
    _student_logged_in(client)

    response = client.get(reverse("planner:my-schedules"))
    card = _current_schedule_card(response.content.decode())
    assert "目前沒有已加入的課程" in card
    assert "gs-block" not in card
