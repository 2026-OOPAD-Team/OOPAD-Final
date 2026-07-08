"""UC-18 timeslot round-trip through EditCourseView.

Pins the production bug where the edit form's grid posted
``[{"d": 0, "p": ["3"]}]`` while the validator only accepted the legacy
``{day, period_start, period_end}`` shape and the DB stores the
canonical ``{day, period}`` shape — three mutually incompatible shapes,
so every save with timeslots failed validation.

Also pins the metadata contract: slots that survive an edit keep their
extended wall-clock fields (``period_code`` / ``school`` /
``start_time`` / ``end_time`` — see
``apps.core.management.commands.import_data``), and an omitted
``timeslots`` field leaves the stored value untouched.
"""
from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from apps.core.models import CourseRecord, SchoolPeriodSchedule, TeacherRecord
from apps.core.services import _cached_period_window

# Extended-shape slot as produced by import_data (wall-clock metadata).
_EXTENDED_MON_3 = {
    "day": 1,
    "period": 3,
    "period_code": "3",
    "school": "ntnu",
    "start_time": "10:20",
    "end_time": "11:10",
}


@pytest.fixture
def teacher_record() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="周老師",
        email="teacher@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )


@pytest.fixture(autouse=True)
def teacher_session(client, teacher_record: TeacherRecord):
    user = User.objects.create_user(
        username=teacher_record.email,
        email=teacher_record.email,
        password="testpass",
        is_staff=True,
    )
    client.force_login(user)
    return user


@pytest.fixture(autouse=True)
def clear_period_window_cache():
    """``get_period_window`` is lru_cached across tests; the DB is not."""
    _cached_period_window.cache_clear()
    yield
    _cached_period_window.cache_clear()


@pytest.fixture
def course_record(teacher_record: TeacherRecord) -> CourseRecord:
    return CourseRecord.objects.create(
        code="CSIE3140",
        name="軟體工程",
        credits=3,
        teacher=teacher_record,
        category="elective",
        timeslots=[dict(_EXTENDED_MON_3), {"day": 2, "period": 5}],
    )


def _edit_url(course: CourseRecord) -> str:
    return reverse("teacher:edit", kwargs={"course_code": course.code})


def _post_edit(client, course: CourseRecord, **extra):
    data = {
        "code": course.code,
        "name": course.name,
        "classroom": "Room 101",
        "capacity": "60",
    }
    data.update(extra)
    return client.post(_edit_url(course), data=data)


@pytest.mark.django_db
def test_edit_saves_grid_shape_payload_as_canonical(
    client, course_record: CourseRecord,
) -> None:
    """Requirement 1/2 — the exact payload the grid emits must save."""
    response = _post_edit(
        client, course_record,
        timeslots='[{"d": 2, "p": ["6", "7"]}]',
    )

    assert response.status_code == 302

    course_record.refresh_from_db()
    assert course_record.timeslots == [
        {"day": 3, "period": 6},
        {"day": 3, "period": 7},
    ]


@pytest.mark.django_db
def test_edit_accepts_legacy_shape_and_normalises(
    client, course_record: CourseRecord,
) -> None:
    response = _post_edit(
        client, course_record,
        timeslots='[{"day": 4, "period_start": "A", "period_end": "B"}]',
    )

    assert response.status_code == 302

    course_record.refresh_from_db()
    assert course_record.timeslots == [
        {"day": 4, "period": 11},
        {"day": 4, "period": 12},
    ]


@pytest.mark.django_db
def test_edit_preserves_metadata_for_unchanged_slots(
    client, course_record: CourseRecord,
) -> None:
    """Requirement 4 — keeping (day=1, period=3) selected must not strip
    its wall-clock metadata; dropping (2,5) removes it; adding (3,6)
    stores a bare canonical slot when no schedule row exists."""
    response = _post_edit(
        client, course_record,
        timeslots='[{"d": 0, "p": ["3"]}, {"d": 2, "p": ["6"]}]',
    )

    assert response.status_code == 302

    course_record.refresh_from_db()
    assert course_record.timeslots == [
        _EXTENDED_MON_3,
        {"day": 3, "period": 6},
    ]


@pytest.mark.django_db
def test_edit_enriches_new_slots_from_school_period_schedule(
    client, course_record: CourseRecord,
) -> None:
    """Requirement 4 — a newly added slot (one whose (day, period) is
    not in the stored list) picks up wall-clock data from
    SchoolPeriodSchedule when the row exists."""
    SchoolPeriodSchedule.objects.create(
        school="ntnu",
        campus="",
        period_code="7",
        start_time="14:20",
        end_time="15:10",
    )

    response = _post_edit(
        client, course_record,
        timeslots='[{"d": 1, "p": ["7"]}]',
    )

    assert response.status_code == 302

    course_record.refresh_from_db()
    assert course_record.timeslots == [
        {
            "day": 2,
            "period": 7,
            "period_code": "7",
            "school": "ntnu",
            "start_time": "14:20",
            "end_time": "15:10",
        },
    ]


@pytest.mark.django_db
def test_edit_without_timeslots_field_keeps_stored_slots(
    client, course_record: CourseRecord,
) -> None:
    """Requirement 3 — no ``timeslots`` key in the POST means the grid
    was untouched; the stored slots (metadata included) stay intact."""
    response = _post_edit(client, course_record)

    assert response.status_code == 302

    course_record.refresh_from_db()
    assert course_record.timeslots == [
        _EXTENDED_MON_3,
        {"day": 2, "period": 5},
    ]


@pytest.mark.django_db
def test_edit_page_renders_existing_slots_in_grid_shape(
    client, course_record: CourseRecord,
) -> None:
    """Requirement 5 — the template feeds ``timeslots_json`` straight
    into ``TimeSlotGrid({selected: ...})``, which understands the
    ``{d, p}`` shape only; canonical DB slots must be converted."""
    response = client.get(_edit_url(course_record))

    assert response.status_code == 200
    assert json.loads(response.context["timeslots_json"]) == [
        {"d": 0, "p": ["3"]},
        {"d": 1, "p": ["5"]},
    ]


@pytest.mark.django_db
def test_edit_page_wires_submit_time_grid_sync(
    client, course_record: CourseRecord,
) -> None:
    """The hidden input syncs on a 500ms poll; without a submit-time
    flush, a grid change made in the final half-second before submit
    would post a stale value (or stay disabled and be dropped)."""
    response = client.get(_edit_url(course_record))

    assert response.status_code == 200
    assert b"addEventListener('submit', refreshSummary)" in response.content


@pytest.mark.django_db
def test_edit_page_grid_shape_handles_letter_periods_and_legacy_rows(
    client, teacher_record: TeacherRecord,
) -> None:
    course = CourseRecord.objects.create(
        code="CSIE3141",
        name="夜間課程",
        credits=2,
        teacher=teacher_record,
        category="elective",
        timeslots=[
            {"day": 5, "period": 11},
            # Legacy row shape written by the pre-fix create form.
            {"day": 2, "period_start": "3", "period_end": "4"},
        ],
    )

    response = client.get(_edit_url(course))

    assert response.status_code == 200
    assert json.loads(response.context["timeslots_json"]) == [
        {"d": 1, "p": ["3", "4"]},
        {"d": 4, "p": ["A"]},
    ]
