"""Smoke tests for the redesigned HomeView (0-mock rewrite).

The previous home page rendered hardcoded HTML cards ("張教授", "資料結構
A+ 42%"). The rewrite drives every card section from real ORM rows via
``_build_home_payload``. These tests pin the contract that the React-
adjacent home template depends on.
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


def _seed_student_with_one_course() -> StudentRecord:
    teacher = TeacherRecord.objects.create(
        name="林教授",
        email="lin@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )
    course = CourseRecord.objects.create(
        code="CSIE2110",
        name="資料結構",
        credits=3,
        teacher=teacher,
        category="required",
        timeslots=[{"day": 1, "period": 3}],
        capacity=40,
    )
    student = StudentRecord.objects.create(
        student_id="s001",
        name="黃以謙",
        department="CSIE",
        grade=2,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course,
        semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    return student


def test_anonymous_payload_marks_unavailable(client) -> None:
    """Anonymous + no DEBUG fallback → page renders but available=False."""
    response = client.get("/")
    assert response.status_code == 200
    payload = json.loads(response.context["home_payload_json"])
    # In DEBUG/pytest the resolve_authenticated_student helper falls
    # back to the first seeded student. Without a student in the DB
    # the payload should advertise unavailable instead of crashing.
    assert payload["available"] is False
    # Empty lists, not missing keys — the template loops over them.
    assert payload["recommendations"] == []
    assert payload["week_events"] == []
    assert payload["following_teachers"] == []
    assert payload["conflicts"] == []
    # Key dates are constant data, NOT per-student, so they're always
    # populated regardless of auth state.
    assert len(payload["key_dates"]) > 0


def test_payload_for_enrolled_student_includes_teacher_and_week_event(client) -> None:
    student = _seed_student_with_one_course()
    response = client.get("/")
    assert response.status_code == 200
    payload = json.loads(response.context["home_payload_json"])

    assert payload["available"] is True
    assert payload["student"]["student_id"] == student.student_id
    assert payload["student"]["name"] == "黃以謙"

    # Stats reflect the one enrolled 3-credit course.
    assert payload["stats"]["course_count"] == 1
    assert payload["stats"]["current_credits"] == 3
    # No PLANNED rows → candidate_pool is 0; no TimetableVersionRecord
    # rows → version_count is 0.
    assert payload["stats"]["candidate_pool"] == 0
    assert payload["stats"]["version_count"] == 0

    # Week event includes the enrolled course on Monday period 3.
    weekday_events = [
        e for e in payload["week_events"] if e["day"] == 1
    ]
    assert any(e["course_code"] == "CSIE2110" for e in weekday_events)

    # Following-teachers proxy from enrolled courses.
    teacher_names = [t["name"] for t in payload["following_teachers"]]
    assert "林教授" in teacher_names


def test_payload_flags_conflicts_in_alert_card(client) -> None:
    """Two enrolled courses sharing day+period produce a conflict entry."""
    teacher = TeacherRecord.objects.create(
        name="陳教授", email="chen@ntnu.edu.tw",
        department="CSIE", title="教授",
    )
    course_a = CourseRecord.objects.create(
        code="CSIE3010",
        name="演算法",
        credits=3,
        teacher=teacher,
        category="required",
        timeslots=[{"day": 2, "period": 5}],
        capacity=40,
    )
    course_b = CourseRecord.objects.create(
        code="CSIE3020",
        name="機器學習",
        credits=3,
        teacher=teacher,
        category="elective",
        timeslots=[{"day": 2, "period": 5}],
        capacity=40,
    )
    student = StudentRecord.objects.create(
        student_id="s002", name="同學", department="CSIE", grade=3,
    )
    for course in (course_a, course_b):
        StudentCourseEnrollmentRecord.objects.create(
            student=student, course=course, semester=current_semester.CODE,
            status=StudentCourseEnrollmentRecord.Status.ENROLLED,
        )

    response = client.get("/")
    payload = json.loads(response.context["home_payload_json"])
    assert payload["conflicts"], "expected a conflict entry"
    first = payload["conflicts"][0]
    assert {first["a_code"], first["b_code"]} == {"CSIE3010", "CSIE3020"}
    # The to-do list surfaces the conflict as a danger-toned item.
    first_todo = payload["todos"][0]
    assert first_todo["tone"] == "danger"


def test_template_renders_real_student_name_no_hardcoded_wang(client) -> None:
    """Hero greeting must use the real student name; no leftover '王同學'."""
    _seed_student_with_one_course()
    response = client.get("/")
    body = response.content.decode("utf-8")
    assert "黃以謙" in body
    # The literal '王同學' that used to live in the template should be gone.
    assert "王同學" not in body
    # Hardcoded "張教授 A+ 42%" demo card was deleted.
    assert "張教授" not in body
    assert "A+ 42%" not in body


# ---------------------------------------------------------------------------
# F27 / F29a — home recommendation cards get the 加入候選 action
# ---------------------------------------------------------------------------


def test_home_recommendation_card_has_candidate_add_form(client) -> None:
    """A recommended course on the home dashboard must carry the same
    candidate-add form + button the search cards use, targeting the
    shared /planner/candidates/add/ endpoint."""
    teacher = TeacherRecord.objects.create(
        name="王教授", email="wang-rec@ntnu.edu.tw",
        department="CSIE", title="教授",
    )
    CourseRecord.objects.create(
        code="CSU3300", name="離散數學", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 1, "period": 2}], capacity=40,
    )
    # Seeded student (no enrollments) → every slot is free, so the
    # recommender surfaces the one catalog course.
    StudentRecord.objects.create(
        student_id="s900", name="推薦同學", department="CSIE", grade=2,
    )
    content = client.get("/").content.decode()
    assert 'action="/planner/candidates/add/"' in content
    assert 'id="candidate-add-CSU3300"' in content
    assert 'form="candidate-add-CSU3300"' in content
    assert 'name="course_code" value="CSU3300"' in content
    assert "加入候選" in content


def test_home_page_renders_candidate_banner(client) -> None:
    content = client.get(
        "/", {"candidate_added": "CSU3300"},
    ).content.decode()
    assert "已將 CSU3300 加入候選池" in content


# ---------------------------------------------------------------------------
# F07-1 — home 候選池 stat reads the real CandidatePoolRecord
# ---------------------------------------------------------------------------


def test_home_candidate_pool_counts_real_pool_not_planned_rows(client) -> None:
    """F07-1: the home 候選池 stat must read the real CandidatePoolRecord,
    not the PLANNED enrollment rows. A student who has candidates saved but
    zero PLANNED enrollment rows must not see an empty pool."""
    from apps.planner.models import CandidatePoolRecord

    # Seeds a student with ONE ENROLLED course and NO PLANNED rows.
    student = _seed_student_with_one_course()
    CandidatePoolRecord.objects.create(
        student=student,
        entries=[
            {"bucket": "grp1", "code": "CSIE2110"},
            {"bucket": "grp2", "code": "CSU3300"},
        ],
        groups=[
            {"id": "grp1", "name": "", "order": 0},
            {"id": "grp2", "name": "", "order": 1},
        ],
    )
    response = client.get("/")
    payload = json.loads(response.context["home_payload_json"])

    # Two distinct candidates in the pool → stat is 2, despite zero PLANNED
    # enrollment rows (the old code counted PLANNED and showed 0).
    assert payload["stats"]["candidate_pool"] == 2
    # The to-do list surfaces the non-empty pool.
    todo_labels = [t["label"] for t in payload["todos"]]
    assert any("候選池中還有 2 門課" in label for label in todo_labels)


def test_home_candidate_pool_zero_when_no_pool_record(client) -> None:
    """A student with no CandidatePoolRecord reports an empty pool even when
    PLANNED enrollment rows exist (PLANNED is not the candidate pool)."""
    student = _seed_student_with_one_course()
    course = CourseRecord.objects.get(code="CSIE2110")
    # A PLANNED row must NOT count toward the candidate-pool stat any more.
    other = CourseRecord.objects.create(
        code="CSU9001", name="計畫課", credits=3, teacher=course.teacher,
        category="elective", timeslots=[{"day": 5, "period": 6}], capacity=40,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=other, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )
    response = client.get("/")
    payload = json.loads(response.context["home_payload_json"])
    assert payload["stats"]["candidate_pool"] == 0


# ---------------------------------------------------------------------------
# Key-date sidebar (Bug 1) — 114-2 calendar + all-past empty state
# ---------------------------------------------------------------------------


def test_key_dates_mid_semester_shows_a_mix_of_past_and_upcoming() -> None:
    """Loading the dashboard mid-term should surface both halves of the
    term — the page used to render every row as '已結束' because the
    constant only listed the PREVIOUS term's dates, all past by then."""
    from datetime import date, timedelta

    from apps.courses.views import _build_key_dates

    # Eight weeks in: past the add-drop deadlines, short of the finals.
    mid_term = date.fromisoformat(current_semester.START_MONDAY) + timedelta(weeks=8)
    rows = _build_key_dates(mid_term)

    # Empty-state fallback only kicks in when EVERY row is past.
    assert all("is_empty_state" not in r for r in rows)
    assert any(r["is_past"] for r in rows), f"nothing past at {mid_term}: {rows}"
    upcoming = [r for r in rows if not r["is_past"] and not r["is_today"]]
    assert len(upcoming) >= 2, (
        f"expected at least 2 upcoming entries, got rows={rows}"
    )


def test_every_shipped_key_date_belongs_to_the_term_it_is_filed_under() -> None:
    """The sidebar labels these dates with the live 本學期 code, so a row
    whose date falls outside that term's own calendar window is the page
    asserting something false under an authoritative-looking heading."""
    from apps.courses.views import NTNU_KEY_DATES_BY_TERM

    for code, entries in NTNU_KEY_DATES_BY_TERM.items():
        year, term = current_semester.parse_code(code)
        for entry in entries:
            assert current_semester.start_monday_matches_term(
                entry["date"], year, term,
            ), f"{code} calendar row {entry['date']} is outside the {code} window"


def test_the_opening_key_date_is_the_configured_terms_first_teaching_day() -> None:
    from apps.courses.views import current_term_key_dates

    entries = current_term_key_dates()
    assert entries, f"no home-page calendar for {current_semester.CODE}"
    assert entries[0]["date"].isoformat() == current_semester.START_MONDAY


def test_key_dates_render_nothing_for_a_term_we_have_no_calendar_for(
    monkeypatch,
) -> None:
    """A term whose 校曆 has not been published yet must not borrow
    another term's rows under its own label — the sidebar says so
    instead of asserting wrong dates."""
    from datetime import date

    from apps.courses.views import NTNU_KEY_DATES_BY_TERM, _build_key_dates

    unknown = "119-1"
    assert unknown not in NTNU_KEY_DATES_BY_TERM
    monkeypatch.setattr(current_semester, "CODE", unknown)
    rows = _build_key_dates(date(2030, 9, 10))

    assert len(rows) == 1
    assert rows[0]["is_empty_state"] is True
    assert unknown in rows[0]["label"]
    assert rows[0]["date_label"] == ""


# ---------------------------------------------------------------------------
# The shipped rows must be the registrar's own dates
# ---------------------------------------------------------------------------

# Day-division (日間學制) milestones copied from the 學年度行事曆 published
# by NTNU 教務處 (aa.ntnu.edu.tw): 114 學年度 (本校第387次行政會議通過,
# 114年10月28日1141030110號簽修訂) and 115 學年度 (本校第391次行政會議通過).
# The sidebar used to carry week-level guesses — 加退選截止 3/1 when the
# registrar's deadlines were 3/8 and 3/9, 暑假開始 6/27 when it was 6/15 —
# under a heading that reads as authoritative, which is a date a student
# would act on. Anything the sidebar shows has to appear here.
OFFICIAL_TERM_MILESTONES: dict[str, dict[str, tuple[int, int, int]]] = {
    "114-2": {
        "上課開始": (2026, 2, 23),
        "退選截止": (2026, 3, 8),
        "加選截止": (2026, 3, 9),
        "期中考試": (2026, 4, 13),   # 4/13-18
        "期末考試": (2026, 6, 8),    # 6/8-13
        "暑假開始": (2026, 6, 15),
    },
    "115-1": {
        "上課開始": (2026, 9, 7),
        "退選截止": (2026, 9, 20),
        "加選截止": (2026, 9, 21),
        "期中考試": (2026, 10, 26),  # 10/26-31
        "期末考試": (2026, 12, 21),  # 12/21-26
        "寒假開始": (2026, 12, 28),
    },
}


def test_no_shipped_key_date_is_invented() -> None:
    from datetime import date

    from apps.courses.views import NTNU_KEY_DATES_BY_TERM

    for code, entries in NTNU_KEY_DATES_BY_TERM.items():
        official = OFFICIAL_TERM_MILESTONES.get(code)
        assert official, f"no official calendar recorded for {code}"
        allowed = {date(*parts) for parts in official.values()}
        for entry in entries:
            assert entry["date"] in allowed, (
                f"{code} row 「{entry['label']}」 {entry['date']} is not in the "
                f"official 學年度行事曆"
            )


def test_the_configured_terms_calendar_covers_the_milestones_students_act_on(
) -> None:
    """開學, 加退選 and both examination weeks, or the sidebar is decoration."""
    from datetime import date

    from apps.courses.views import current_term_key_dates

    official = OFFICIAL_TERM_MILESTONES[current_semester.CODE]
    shown = {entry["date"] for entry in current_term_key_dates()}

    for milestone in ("上課開始", "退選截止", "加選截止", "期中考試", "期末考試"):
        assert date(*official[milestone]) in shown, (
            f"{current_semester.CODE} sidebar is missing {milestone}"
        )


def test_key_dates_collapse_to_empty_state_when_all_past() -> None:
    """A request landing after the term's last milestone should collapse
    the row of 已結束 badges into a single empty-state message."""
    from datetime import timedelta

    from apps.courses.views import _build_key_dates, current_term_key_dates

    last = max(entry["date"] for entry in current_term_key_dates())
    rows = _build_key_dates(last + timedelta(days=1))
    assert len(rows) == 1
    assert rows[0]["is_empty_state"] is True
    assert "本學期已結束" in rows[0]["label"]
    # The empty-state row carries no calendar date so the template
    # skips the date-label column.
    assert rows[0]["date_label"] == ""
