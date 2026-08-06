"""A course's meeting time belongs to a TERM, not to the catalog row.

``import_term_offerings`` is deliberately additive: it creates a
``CourseRecord`` for a code the catalog has never seen and NEVER updates
one that already exists, because that row carries whatever a teacher
edited through the portal (F03). Every scheduling reader, however, read
``CourseRecord.timeslots`` / ``CourseRecord.classroom``: the timetable
grid, conflict detection, the UC-1 time filters and the UC-16 ICS
export. ``CourseOfferingTimeSlot`` — the per-term meeting times both
importers write — was read nowhere at all.

Measured on a production-shaped database, 1295 of the 2160 course codes
already in the catalog meet at a different time in 115-1 than the
catalog row says, and 1863 sit in a different room. So the morning after
the term moves, more than half of the courses students actually take
would show last year's schedule on their timetable, in their conflict
warnings and in their exported calendar.

The rule these tests pin, in precedence order:

1. a teacher's override for THIS term (the portal edit must win, and it
   must survive a re-import of the same term),
2. the term's own ``CourseOffering`` when it carries timeslot rows,
3. the ``CourseRecord`` catalog row, for terms that have no offering —
   and for an offering row that carries no timeslot rows at all, which
   is what ``seed_data`` writes and what the importer leaves behind when
   it drops a slot whose period code it cannot resolve. An offering
   without slots means "this term says nothing about the schedule", not
   "this course never meets".
"""
from __future__ import annotations

import io
import json
import logging
import re

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.core import semester as current_semester
from apps.core.models import (
    CourseOffering,
    CourseOfferingTimeSlot,
    CourseRecord,
    CourseTermScheduleOverride,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.core.services import _cached_period_window
from apps.core.term_schedule import (
    SOURCE_CATALOG,
    SOURCE_OFFERING,
    current_term_index,
    effective_schedule,
    sync_teacher_override,
)

pytestmark = pytest.mark.django_db

COURSE_CODE = "TRM0001"
COURSE_NAME = "作業系統"

# The catalog row keeps LAST year's meeting: Monday period 3, 誠 101.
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
CATALOG_ROOM = "誠 101"

# This term's offering meets Thursday period 7 (14:20-15:10) in 博愛 202.
TERM_DAY = 4
TERM_PERIOD_CODE = "7"
TERM_PERIOD_INT = 7
TERM_ROOM = "博愛 202"


@pytest.fixture(autouse=True)
def _period_table():
    """Real NTNU period rows — the period_code -> 1..15 map reads them."""
    call_command("setup_schedules", stdout=io.StringIO())
    _cached_period_window.cache_clear()
    cache.clear()
    yield
    _cached_period_window.cache_clear()
    cache.clear()


def _teacher(email: str = "term@example.edu") -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="周教授", email=email, department="CSIE", title="教授",
    )


def _catalog_course(
    teacher: TeacherRecord,
    *,
    code: str = COURSE_CODE,
    name: str = COURSE_NAME,
    timeslots: list | None = None,
    classroom: str = CATALOG_ROOM,
) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code,
        name=name,
        credits=3,
        teacher=teacher,
        category="elective",
        timeslots=[dict(s) for s in (timeslots or CATALOG_SLOTS)],
        classroom=classroom,
        capacity=50,
    )


def _offering(
    course: CourseRecord,
    *,
    day: int | None = TERM_DAY,
    period_code: str = TERM_PERIOD_CODE,
    start: str = "14:20",
    end: str = "15:10",
    classroom: str = TERM_ROOM,
    serial: str = "0001",
    year: int | None = None,
    term: int | None = None,
) -> CourseOffering:
    """One CourseOffering for the term, with (or without) a timeslot row."""
    offering = CourseOffering.objects.create(
        school=course.school,
        year=current_semester.YEAR if year is None else year,
        term=current_semester.TERM if term is None else term,
        serial_number=serial,
        course_code=course.code,
        name=course.name,
        credits=course.credits,
        teacher_name=course.teacher.name if course.teacher else "",
        category=course.category,
        classroom=classroom,
        capacity=course.capacity,
    )
    if day is not None:
        CourseOfferingTimeSlot.objects.create(
            offering=offering,
            day=day,
            period_code=period_code,
            start_time=start,
            end_time=end,
        )
    return offering


def _student_logged_in(client: Client, sid: str = "trm01") -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id=sid, name="課表學生", department="CSIE", grade=2,
    )
    client.force_login(User.objects.create_user(username=sid, password="x"))
    return student


def _enroll(student: StudentRecord, course: CourseRecord) -> None:
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course,
        semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )


def _grid_card(html: str) -> str:
    start = html.index("當前課表")
    return html[start:html.index("</section>", start)]


def _cell(card: str, day: int, period: int) -> str:
    match = re.search(rf'data-slot="{day}-{period}"[^>]*>(.*?)</div>', card, re.S)
    return match.group(1) if match else ""


def _login_teacher(client: Client, teacher: TeacherRecord) -> None:
    client.force_login(
        User.objects.create_user(
            username=teacher.email, email=teacher.email, password="pw",
        ),
    )


def _post_edit(client: Client, course: CourseRecord, **extra):
    data = {
        "code": course.code,
        "name": course.name,
        "classroom": course.classroom,
        "capacity": str(course.capacity),
    }
    data.update(extra)
    return client.post(
        reverse("teacher:edit", kwargs={"course_code": course.code}), data=data,
    )


# ---------------------------------------------------------------------------
# 1. The timetable grid
# ---------------------------------------------------------------------------


def test_timetable_grid_shows_this_terms_meeting_time(client):
    """UC-5 當前課表 must render Thursday 7, not last year's Monday 3."""
    student = _student_logged_in(client)
    course = _catalog_course(_teacher())
    _offering(course)
    _enroll(student, course)

    card = _grid_card(client.get(reverse("planner:my-schedules")).content.decode())

    assert COURSE_NAME in _cell(card, day=TERM_DAY, period=TERM_PERIOD_INT)
    assert COURSE_NAME not in _cell(card, day=1, period=3)


def test_course_detail_header_shows_this_terms_room_beside_its_time(client):
    """UC-11's header prints the room and the meeting time side by side.

    Taking the room off the catalog row while the time is term-resolved
    renders exactly the mixed state the resolution order exists to
    prevent: this term's hour next to last term's classroom.
    """
    _student_logged_in(client)
    course = _catalog_course(_teacher())
    _offering(course)

    html = client.get(
        reverse("reviews:detail", kwargs={"course_code": course.code}),
    ).content.decode()

    assert f"週四 第 {TERM_PERIOD_INT} 節" in html
    assert TERM_ROOM in html
    assert CATALOG_ROOM not in html


# ---------------------------------------------------------------------------
# 2. UC-16 ICS export
# ---------------------------------------------------------------------------


def _ics_stamp(day: int, clock: str) -> str:
    from datetime import date, timedelta

    monday = date.fromisoformat(current_semester.START_MONDAY)
    when = monday + timedelta(days=day - 1)
    return f"DTSTART;TZID=Asia/Taipei:{when:%Y%m%d}T{clock}00"


def test_ics_export_uses_this_terms_meeting_time(client):
    student = _student_logged_in(client)
    course = _catalog_course(_teacher())
    _offering(course)
    _enroll(student, course)

    body = client.post(
        reverse("personalization:calendar"), {"adapter": "ics"},
    ).content.decode()

    assert _ics_stamp(TERM_DAY, "1420") in body
    assert _ics_stamp(1, "1020") not in body


# ---------------------------------------------------------------------------
# 3. UC-1 search time filter
# ---------------------------------------------------------------------------


def test_search_no_conflict_filter_uses_this_terms_meeting_times(client):
    """不衝堂 must compare the times the student actually attends.

    ``TRM0002`` collides with the enrolled course only under this term's
    offerings; ``TRM0003`` collides only under the stale catalog rows.
    """
    student = _student_logged_in(client)
    teacher = _teacher()
    enrolled = _catalog_course(teacher)
    clashes_now = _catalog_course(
        teacher, code="TRM0002", name="計算機網路",
        timeslots=[{"day": 2, "period": 5}],
    )
    clashed_last_year = _catalog_course(
        teacher, code="TRM0003", name="編譯器",
        timeslots=[dict(s) for s in CATALOG_SLOTS],
    )
    _offering(enrolled, serial="0001")
    _offering(clashes_now, serial="0002")
    _enroll(student, enrolled)

    codes = {
        c.code for c in client.get(
            reverse("courses:search"), {"no_conflict": "1"},
        ).context["results"]
    }

    assert clashes_now.code not in codes
    assert clashed_last_year.code in codes


def test_search_cards_show_this_terms_meeting_time(client):
    _student_logged_in(client)
    course = _catalog_course(_teacher())
    _offering(course)

    cards = {
        c["code"]: c
        for c in client.get(reverse("courses:search")).context["results_cards"]
    }

    assert cards[COURSE_CODE]["timeslots_display"] == "週四 7節"


# ---------------------------------------------------------------------------
# 4. Conflict detection
# ---------------------------------------------------------------------------


def test_conflicts_are_detected_on_this_terms_meeting_times(client):
    """Two courses that only collide in the CURRENT term must be flagged."""
    student = _student_logged_in(client)
    teacher = _teacher()
    first = _catalog_course(teacher)
    second = _catalog_course(
        teacher,
        code="TRM0002",
        name="計算機網路",
        timeslots=[{"day": 2, "period": 5}],
    )
    _offering(first, serial="0001")
    _offering(second, serial="0002")
    _enroll(student, first)
    _enroll(student, second)

    card = _grid_card(client.get(reverse("planner:my-schedules")).content.decode())
    cell = _cell(card, day=TERM_DAY, period=TERM_PERIOD_INT)

    assert "衝堂" in cell
    assert COURSE_NAME in cell
    assert "計算機網路" in cell


# ---------------------------------------------------------------------------
# 5. The teacher's edit still wins
# ---------------------------------------------------------------------------


def test_a_teacher_edit_beats_the_terms_offering(client):
    """UC-18: the portal edit is authoritative for the term it was made in."""
    teacher = _teacher()
    course = _catalog_course(teacher)
    _offering(course)
    student = StudentRecord.objects.create(
        student_id="trm02", name="課表學生", department="CSIE", grade=2,
    )
    _enroll(student, course)

    _login_teacher(client, teacher)
    # The grid posts 0-indexed days: Wednesday period 5.
    response = _post_edit(client, course, timeslots='[{"d": 2, "p": ["5"]}]')
    assert response.status_code == 302

    client.logout()
    client.force_login(
        User.objects.create_user(username=student.student_id, password="x"),
    )
    card = _grid_card(client.get(reverse("planner:my-schedules")).content.decode())

    assert COURSE_NAME in _cell(card, day=3, period=5)
    assert COURSE_NAME not in _cell(card, day=TERM_DAY, period=TERM_PERIOD_INT)
    # The edit is not lost: the catalog row keeps carrying it too.
    course.refresh_from_db()
    assert [(s["day"], s["period"]) for s in course.timeslots] == [(3, 5)]


def test_a_teacher_edit_survives_a_re_import_of_the_same_term(client, tmp_path):
    """The reason the override is its own table.

    ``import_term_offerings._sync_timeslots`` rewrites a term's
    ``CourseOfferingTimeSlot`` rows wholesale, so an edit parked on the
    offering would be reverted the next time the operator re-ran the
    import — the same class of regression F03 exists to prevent.
    """
    teacher = _teacher()
    edited = _catalog_course(teacher)
    untouched = _catalog_course(
        teacher, code="TRM0009", name="離散數學",
        timeslots=[{"day": 2, "period": 5}],
    )
    _offering(edited, serial="0001")
    _offering(untouched, serial="0002")
    student = StudentRecord.objects.create(
        student_id="trm03", name="課表學生", department="CSIE", grade=2,
    )
    _enroll(student, edited)
    _enroll(student, untouched)

    _login_teacher(client, teacher)
    assert _post_edit(
        client, edited, timeslots='[{"d": 2, "p": ["5"]}]',
    ).status_code == 302

    # The term is re-imported, and this time it moves both courses to
    # Friday period 2.
    payload = [
        {
            "serial_number": serial,
            "course_code": course.code,
            "name": course.name,
            "credits": course.credits,
            "category": course.category,
            "classroom": TERM_ROOM,
            "capacity": course.capacity,
            "teacher_name": teacher.name,
            "timeslots": [{"day": 5, "period": "2"}],
        }
        for serial, course in (("0001", edited), ("0002", untouched))
    ]
    path = tmp_path / "offerings.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    call_command(
        "import_term_offerings",
        "--school", "ntnu",
        "--year", str(current_semester.YEAR),
        "--term", str(current_semester.TERM),
        "--file", str(path),
        stdout=io.StringIO(),
    )

    client.logout()
    client.force_login(
        User.objects.create_user(username=student.student_id, password="x"),
    )
    card = _grid_card(client.get(reverse("planner:my-schedules")).content.decode())

    # The teacher's Wednesday 5 survived the import untouched...
    assert COURSE_NAME in _cell(card, day=3, period=5)
    assert COURSE_NAME not in _cell(card, day=5, period=2)
    # ...while the course nobody edited follows the freshly imported term.
    assert "離散數學" in _cell(card, day=5, period=2)


def test_the_edit_form_shows_the_schedule_students_see(client):
    """A teacher who opens the form must see THIS term's grid selection.

    Seeding the grid from the catalog row would show last year's slot and
    invite the teacher to "fix" it back to a time nobody is teaching.
    """
    teacher = _teacher()
    course = _catalog_course(teacher)
    _offering(course)
    _login_teacher(client, teacher)

    response = client.get(
        reverse("teacher:edit", kwargs={"course_code": course.code}),
    )

    assert json.loads(response.context["timeslots_json"]) == [
        {"d": TERM_DAY - 1, "p": [TERM_PERIOD_CODE]},
    ]


# ---------------------------------------------------------------------------
# 6. Fallbacks — the cases that must NOT change
# ---------------------------------------------------------------------------


def test_a_course_with_no_offering_this_term_keeps_the_catalog_row(client):
    student = _student_logged_in(client)
    course = _catalog_course(_teacher())
    _enroll(student, course)

    card = _grid_card(client.get(reverse("planner:my-schedules")).content.decode())

    assert COURSE_NAME in _cell(card, day=1, period=3)


def test_an_offering_with_no_timeslot_rows_keeps_the_catalog_row(client):
    """``seed_data`` writes exactly this shape; it must not blank the grid."""
    student = _student_logged_in(client)
    course = _catalog_course(_teacher())
    _offering(course, day=None, classroom="")
    _enroll(student, course)

    card = _grid_card(client.get(reverse("planner:my-schedules")).content.decode())

    assert COURSE_NAME in _cell(card, day=1, period=3)


def test_a_slot_whose_period_code_is_unmappable_is_dropped_not_guessed(caplog):
    """NTNU's "0" early-bird hour has no 1..15 integer.

    Every reader keys cells on that integer, so a guessed value would
    put a class in the wrong row. The slot is dropped with a log line,
    which leaves the offering with no usable rows and hands the answer
    back to the catalog.
    """
    course = _catalog_course(_teacher())
    _offering(course, period_code="0", start="07:10", end="08:00")

    with caplog.at_level(logging.WARNING, logger="apps.core.term_schedule"):
        schedule = effective_schedule(course)

    assert schedule.source == SOURCE_CATALOG
    assert "unmappable period code" in caplog.text


# ---------------------------------------------------------------------------
# 7. The accessor's own contract
# ---------------------------------------------------------------------------


def test_the_room_comes_from_whichever_source_supplied_the_slots():
    """No mixing: this term's time must never sit next to last term's room."""
    course = _catalog_course(_teacher())
    _offering(course, classroom="")

    schedule = effective_schedule(course)

    assert schedule.source == SOURCE_OFFERING
    assert [(s["day"], s["period"]) for s in schedule.timeslots] == [
        (TERM_DAY, TERM_PERIOD_INT),
    ]
    # 教室未定 is honest; CATALOG_ROOM here would be last year's room.
    assert schedule.classroom == ""


def test_a_multi_section_course_answers_with_its_own_teachers_section():
    """115-1 lists 3243 sections over 2372 codes; enrolment is by code.

    The system cannot tell which 開課序號 a student sits in, so the pick
    has to be deterministic: the catalog row's own instructor first,
    then the lowest serial number.
    """
    teacher = _teacher()
    course = _catalog_course(teacher)
    # Lower serial, taught by somebody else.
    other = CourseOffering.objects.create(
        school="ntnu", year=current_semester.YEAR, term=current_semester.TERM,
        serial_number="0001", course_code=course.code, name=course.name,
        credits=3, teacher_name="別的老師", category="elective",
        classroom="其他 101", capacity=50,
    )
    CourseOfferingTimeSlot.objects.create(
        offering=other, day=2, period_code="5",
        start_time="12:20", end_time="13:10",
    )
    _offering(course, serial="0002")

    schedule = effective_schedule(course)

    assert [(s["day"], s["period"]) for s in schedule.timeslots] == [
        (TERM_DAY, TERM_PERIOD_INT),
    ]
    assert schedule.classroom == TERM_ROOM


def test_the_override_is_retired_when_the_teacher_agrees_with_the_term_again():
    """An override outliving its disagreement would freeze a stale time."""
    course = _catalog_course(_teacher())
    _offering(course)

    moved = sync_teacher_override(
        course,
        timeslots=[{"day": 3, "period": 5}],
        classroom="誠 105",
    )
    assert moved == "created"
    assert CourseTermScheduleOverride.objects.count() == 1

    back = sync_teacher_override(
        course,
        timeslots=[{"day": TERM_DAY, "period": TERM_PERIOD_INT}],
        classroom=TERM_ROOM,
    )

    assert back == "cleared"
    assert CourseTermScheduleOverride.objects.count() == 0
    assert effective_schedule(course).source == SOURCE_OFFERING


def test_no_override_row_is_written_for_a_term_with_no_offering():
    """The catalog row the caller just saved is already the answer."""
    course = _catalog_course(_teacher())

    outcome = sync_teacher_override(
        course,
        timeslots=[dict(s) for s in CATALOG_SLOTS],
        classroom=CATALOG_ROOM,
    )

    assert outcome == "unchanged"
    assert not CourseTermScheduleOverride.objects.exists()


def test_one_index_answers_for_many_courses_without_extra_queries():
    """Catalog-wide readers must not pay per-course resolution."""
    teacher = _teacher()
    courses = []
    for i in range(6):
        course = _catalog_course(teacher, code=f"TRM10{i:02d}", name=f"課程{i}")
        _offering(course, serial=f"10{i:02d}")
        courses.append(course)

    with CaptureQueriesContext(connection) as captured:
        index = current_term_index(courses)
        resolved = [index.schedule_for(c) for c in courses]

    assert {s.source for s in resolved} == {SOURCE_OFFERING}
    # offerings + their slots + the period table + overrides.
    assert len(captured.captured_queries) <= 4


def test_another_terms_offering_does_not_move_this_terms_schedule(client):
    """Older terms in the fixture have offerings too — they must be ignored."""
    student = _student_logged_in(client)
    course = _catalog_course(_teacher())
    _offering(course, day=2, period_code="5", start="12:20", end="13:10",
              year=current_semester.YEAR - 1, term=1, serial="9001")
    _enroll(student, course)

    card = _grid_card(client.get(reverse("planner:my-schedules")).content.decode())

    assert COURSE_NAME in _cell(card, day=1, period=3)
    assert COURSE_NAME not in _cell(card, day=2, period=5)
