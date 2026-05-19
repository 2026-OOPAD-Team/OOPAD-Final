"""UC-1 integration test for the grid-period filter contract.

The grid (``static/js/timeslot-grid.js``) emits ``selected_slots`` as
``"<day_index>_<period_code>"`` pairs where ``day_index`` is 0-based
(Sun=0..Sat=6) and ``period_code`` is a label from
``apps.courses.views.ALL_PERIODS`` ("1".."10", "A".."E"). Backend
adds 1 to the day index and runs ``PERIOD_TO_INT`` on the label to
get a 1-based ``TimeSlot.period``.

This file pins the contract so we don't silently regress the
off-by-one bug fixed in PR #38: clicking period 3 must filter for
courses occupying period 3, not period 4.
"""
from __future__ import annotations

import pytest
from django.test import Client

from apps.core.models import CourseRecord, TeacherRecord

pytestmark = pytest.mark.django_db


@pytest.fixture
def teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授",
        email="lin-grid@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )


@pytest.fixture
def course_p3(teacher: TeacherRecord) -> CourseRecord:
    """Course occupying only Monday period 3."""
    return CourseRecord.objects.create(
        code="GRID3",
        name="週一 3 節課",
        credits=3,
        teacher=teacher,
        category="required",
        timeslots=[{"day": 1, "period": 3}],
    )


@pytest.fixture
def course_p4(teacher: TeacherRecord) -> CourseRecord:
    """Course occupying only Monday period 4 — used as the negative
    case to catch off-by-one regressions in either direction."""
    return CourseRecord.objects.create(
        code="GRID4",
        name="週一 4 節課",
        credits=3,
        teacher=teacher,
        category="required",
        timeslots=[{"day": 1, "period": 4}],
    )


def test_period_3_click_filters_to_period_3_course(
    course_p3: CourseRecord, course_p4: CourseRecord,
) -> None:
    """Clicking the period 3 grid cell on Monday returns the period-3
    course, not the period-4 course. The pre-fix mapping had ``"3"`` →
    4 so this test would have surfaced the wrong course."""
    # day_index 0 = Monday (the view adds +1 to land on TimeSlot.day=1).
    response = Client().get("/search/", {"selected_slots": "0_3"})
    assert response.status_code == 200
    codes = {c.code for c in response.context["results"]}
    assert "GRID3" in codes
    assert "GRID4" not in codes


def test_period_label_a_maps_to_period_11(teacher: TeacherRecord) -> None:
    """The evening "A" slot is TimeSlot.period 11."""
    CourseRecord.objects.create(
        code="GRIDA",
        name="週二 A 節課",
        credits=2,
        teacher=teacher,
        category="elective",
        timeslots=[{"day": 2, "period": 11}],
    )
    response = Client().get("/search/", {"selected_slots": "1_A"})
    assert response.status_code == 200
    codes = {c.code for c in response.context["results"]}
    assert "GRIDA" in codes


def test_unknown_period_label_is_silently_ignored(
    course_p3: CourseRecord,
) -> None:
    """A label outside ALL_PERIODS (e.g. legacy "0" or junk) doesn't
    crash the view; it just doesn't add a filter."""
    response = Client().get("/search/", {"selected_slots": "0_0,0_3,0_Z"})
    assert response.status_code == 200
    codes = {c.code for c in response.context["results"]}
    # Only the valid "0_3" filter applied → still finds GRID3.
    assert "GRID3" in codes


def test_period_grid_filter_no_match_returns_empty(
    course_p3: CourseRecord, course_p4: CourseRecord,
) -> None:
    """Filtering on a period that no course occupies returns nothing."""
    # "0_5" = Monday period 5 — neither course has that slot.
    response = Client().get("/search/", {"selected_slots": "0_5"})
    assert response.status_code == 200
    codes = {c.code for c in response.context["results"]}
    assert codes == set()
