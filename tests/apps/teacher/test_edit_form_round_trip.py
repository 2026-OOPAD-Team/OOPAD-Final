"""Opening the edit form and saving it unchanged must change nothing.

UC-18's edit page is pre-filled from ``apps.core.term_schedule`` — the
grid and the 教室 box both show what THIS term's offering says, which is
the schedule students actually see. The catalog row keeps its own
(possibly older) copy, and on the 115-1 payload the two disagree for
1857 of the 2160 offered codes.

Nothing in the suite ever posted the form back exactly as rendered, so
that pre-fill silently turned a no-op save into two harmful writes: the
term's room was copied onto the catalog row (leaving this term's room
glued to last term's times, the mixed state the module exists to
prevent) and the resulting "something changed" verdict pushed a
「課程資訊已更新」 announcement to every enrolled student.

These tests render the page, submit back exactly what a browser would
have submitted, and pin both directions: an untouched round trip writes
nothing and announces nothing, while a room the teacher really changed
still reaches the catalog row and still wins over the imported value for
the current term.
"""
from __future__ import annotations

import io
from html.parser import HTMLParser

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.urls import reverse

from apps.core import semester as current_semester
from apps.core.models import (
    CourseOffering,
    CourseOfferingTimeSlot,
    CourseRecord,
    CourseTermScheduleOverride,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    SyllabusAnnouncementRecord,
    TeacherRecord,
)
from apps.core.services import _cached_period_window
from apps.core.term_schedule import SOURCE_OVERRIDE, effective_schedule

pytestmark = pytest.mark.django_db

# The catalog row still carries last term's meeting: Monday period 3.
CATALOG_ROOM = "誠 101"
CATALOG_SLOTS = [
    {
        "day": 1,
        "period": 3,
        "period_code": "3",
        "school": "ntnu",
        "start_time": "10:20",
        "end_time": "11:10",
    },
]

# This term's offering meets Thursday period 7, in a different room.
TERM_ROOM = "博愛 202"
TERM_DAY = 4
TERM_PERIOD_CODE = "7"
TERM_PERIOD_INT = 7

EDITED_ROOM = "綜 305"


@pytest.fixture(autouse=True)
def _period_table():
    """Real NTNU period rows — the period_code -> 1..15 map reads them."""
    call_command("setup_schedules", stdout=io.StringIO())
    _cached_period_window.cache_clear()
    yield
    _cached_period_window.cache_clear()


@pytest.fixture
def teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="周教授", email="round@example.edu", department="CSIE", title="教授",
    )


@pytest.fixture
def course(teacher: TeacherRecord) -> CourseRecord:
    record = CourseRecord.objects.create(
        code="RTP0001",
        name="作業系統",
        credits=3,
        teacher=teacher,
        category="elective",
        timeslots=[dict(slot) for slot in CATALOG_SLOTS],
        classroom=CATALOG_ROOM,
        capacity=50,
        # Spelled out because the form renders a default for either of
        # these when the row leaves them blank, and the first save then
        # materialises that default. Unrelated to the schedule sources
        # under test here, and it would mask them.
        add_rule="不接受加簽",
        applicable_weeks="1-18",
    )
    offering = CourseOffering.objects.create(
        school=record.school,
        year=current_semester.YEAR,
        term=current_semester.TERM,
        serial_number="0001",
        course_code=record.code,
        name=record.name,
        credits=record.credits,
        teacher_name=teacher.name,
        category=record.category,
        classroom=TERM_ROOM,
        capacity=record.capacity,
    )
    CourseOfferingTimeSlot.objects.create(
        offering=offering,
        day=TERM_DAY,
        period_code=TERM_PERIOD_CODE,
        start_time="14:20",
        end_time="15:10",
    )
    return record


@pytest.fixture
def course_without_offering(teacher: TeacherRecord) -> CourseRecord:
    """The other half of the resolution order: the catalog row answers."""
    return CourseRecord.objects.create(
        code="RTP0002",
        name="離散數學",
        credits=3,
        teacher=teacher,
        category="elective",
        timeslots=[dict(slot) for slot in CATALOG_SLOTS],
        classroom=CATALOG_ROOM,
        capacity=50,
        add_rule="不接受加簽",
        applicable_weeks="1-18",
    )


@pytest.fixture
def enrolled_student(course: CourseRecord) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="rtp01", name="修課學生", department="CSIE", grade=2,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course,
        semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    return student


@pytest.fixture(autouse=True)
def teacher_session(client, teacher: TeacherRecord):
    client.force_login(
        User.objects.create_user(
            username=teacher.email, email=teacher.email, password="pw",
        ),
    )


class _FormScraper(HTMLParser):
    """Collect what a browser would submit for every ``<form>`` on a page.

    The edit template hand-writes each control (there is no
    ``{{ form }}`` render), so the only faithful way to test a verbatim
    round trip is to read the markup the teacher's browser received.
    Successful controls only: no name, ``disabled``, or an unchecked
    radio / checkbox means the browser sends nothing.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: list[dict[str, str]] = []
        self._fields: dict[str, str] | None = None
        self._textarea: str | None = None
        self._select: str | None = None
        self._select_has_value = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "form":
            self._fields = {}
            self.forms.append(self._fields)
            return
        if self._fields is None:
            return
        name = attributes.get("name")
        if tag == "input":
            if not name or "disabled" in attributes:
                return
            if attributes.get("type") in {"submit", "button", "reset"}:
                return
            if attributes.get("type") in {"radio", "checkbox"} and (
                "checked" not in attributes
            ):
                return
            self._fields[name] = attributes.get("value") or ""
        elif tag == "textarea" and name:
            self._textarea = name
            self._fields[name] = ""
        elif tag == "select" and name and "disabled" not in attributes:
            self._select = name
            self._select_has_value = False
            self._fields[name] = ""
        elif tag == "option" and self._select is not None:
            value = attributes.get("value") or ""
            # A browser submits the selected option, or the first one
            # when the markup selects none.
            if "selected" in attributes or not self._select_has_value:
                self._fields[self._select] = value
            if "selected" in attributes:
                self._select_has_value = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._fields = None
        elif tag == "textarea":
            self._textarea = None
        elif tag == "select":
            self._select = None

    def handle_data(self, data: str) -> None:
        if self._fields is not None and self._textarea is not None:
            self._fields[self._textarea] += data


def _rendered_payload(html: str) -> dict[str, str]:
    scraper = _FormScraper()
    scraper.feed(html)
    for fields in scraper.forms:
        if "classroom" in fields:
            return fields
    raise AssertionError("no course edit form found in the rendered page")


def _edit_url(course: CourseRecord) -> str:
    return reverse("teacher:edit", kwargs={"course_code": course.code})


def _round_trip_payload(client, course: CourseRecord) -> dict[str, str]:
    page = client.get(_edit_url(course))
    assert page.status_code == 200
    return _rendered_payload(page.content.decode())


def test_the_edit_form_is_prefilled_with_this_terms_room(client, course):
    """Guards the premise of every test below."""
    payload = _round_trip_payload(client, course)

    assert payload["classroom"] == TERM_ROOM
    assert payload["timeslots"] == f'[{{"d": {TERM_DAY - 1}, "p": ["{TERM_PERIOD_CODE}"]}}]'


def test_saving_the_edit_form_unchanged_is_a_no_op(
    client, course, enrolled_student,
):
    """GET the page, POST it back verbatim: nothing may move."""
    payload = _round_trip_payload(client, course)

    response = client.post(_edit_url(course), data=payload)

    assert response.status_code == 302
    course.refresh_from_db()
    # Compared as one snapshot so a failure names every consequence at
    # once: the catalog row must not inherit the term's room or times
    # (that is the "this term's room next to last term's times" mixed
    # state), there is nothing to disagree with so no override row, and
    # no 「課程資訊已更新」 may reach the enrolled student.
    assert {
        "classroom": course.classroom,
        "timeslots": course.timeslots,
        "override_rows": CourseTermScheduleOverride.objects.count(),
        "announcements": SyllabusAnnouncementRecord.objects.count(),
    } == {
        "classroom": CATALOG_ROOM,
        "timeslots": CATALOG_SLOTS,
        "override_rows": 0,
        "announcements": 0,
    }


def test_saving_unchanged_leaves_the_schedule_students_see_untouched(
    client, course,
):
    payload = _round_trip_payload(client, course)

    client.post(_edit_url(course), data=payload)

    schedule = effective_schedule(course)
    assert schedule.classroom == TERM_ROOM
    assert [(s["day"], s["period"]) for s in schedule.timeslots] == [
        (TERM_DAY, TERM_PERIOD_INT),
    ]


def test_a_real_room_edit_still_wins_over_the_imported_value(
    client, course, enrolled_student,
):
    """The other direction: a room the teacher actually typed must stick."""
    payload = _round_trip_payload(client, course)
    payload["classroom"] = EDITED_ROOM

    response = client.post(_edit_url(course), data=payload)

    assert response.status_code == 302
    course.refresh_from_db()
    assert course.classroom == EDITED_ROOM
    # The room the teacher typed wins for THIS term, and it keeps the
    # term's meeting times beside it rather than the catalog's.
    schedule = effective_schedule(course)
    assert schedule.source == SOURCE_OVERRIDE
    assert schedule.classroom == EDITED_ROOM
    assert [(s["day"], s["period"]) for s in schedule.timeslots] == [
        (TERM_DAY, TERM_PERIOD_INT),
    ]
    # A real change is still announced to the enrolled students.
    assert SyllabusAnnouncementRecord.objects.count() == 1


def test_a_course_with_no_offering_still_round_trips_and_still_edits(
    client, course_without_offering,
):
    """The catalog row is the rendered schedule here, so it must behave
    exactly as it did before the term layer existed: an untouched save
    changes nothing, and a room edit lands on the catalog with no
    override row (there is no imported value to overrule)."""
    unchanged = _round_trip_payload(client, course_without_offering)
    assert unchanged["classroom"] == CATALOG_ROOM

    client.post(_edit_url(course_without_offering), data=unchanged)

    course_without_offering.refresh_from_db()
    assert course_without_offering.classroom == CATALOG_ROOM
    assert not SyllabusAnnouncementRecord.objects.exists()

    edited = dict(unchanged, classroom=EDITED_ROOM)
    client.post(_edit_url(course_without_offering), data=edited)

    course_without_offering.refresh_from_db()
    assert course_without_offering.classroom == EDITED_ROOM
    assert effective_schedule(course_without_offering).classroom == EDITED_ROOM
    assert not CourseTermScheduleOverride.objects.exists()


def test_a_real_name_edit_is_still_announced(client, course, enrolled_student):
    """The no-op guard must not silence genuine edits."""
    payload = _round_trip_payload(client, course)
    payload["name"] = "作業系統概論"

    assert client.post(_edit_url(course), data=payload).status_code == 302

    course.refresh_from_db()
    assert course.name == "作業系統概論"
    assert SyllabusAnnouncementRecord.objects.count() == 1
