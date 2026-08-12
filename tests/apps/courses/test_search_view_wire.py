"""UC-1 wire-up regression tests for free-text query + sort.

Pins the contract introduced in fix/search-wire so the filter chips,
the keyword box, the sort dropdown, and the grid all funnel through
the same ``SearchView.get_context_data`` paths.

Scenarios covered:
  * ``?q=`` substring matches against name / code / teacher / dept.
  * ``?sort=enrolled`` orders results by live enrollment desc.
  * ``?sort=code`` orders results lexicographically by code asc.
  * ``?department=通識`` returns rows joined via ``CourseOffering``.
  * ``q`` composes with chip filters — chip filter runs on the
    keyword-narrowed pool, not on the full catalog.
  * ``?sort=garbage`` falls back to the rating default.
"""
from __future__ import annotations

import pytest
from django.test import Client

from apps.core import semester as current_semester
from apps.core.models import (
    CourseOffering,
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def teacher_csie() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授",
        email="lin-wire-csie@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )


@pytest.fixture
def teacher_math() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="王教授",
        email="wang-wire-math@ntnu.edu.tw",
        department="MATH",
        title="副教授",
    )


def _make_course(
    teacher: TeacherRecord,
    code: str,
    name: str,
    *,
    period: int = 3,
) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code,
        name=name,
        credits=3,
        teacher=teacher,
        category="elective",
        timeslots=[{"day": 1, "period": period}],
    )


def test_q_filter_matches_course_name(
    teacher_csie: TeacherRecord, teacher_math: TeacherRecord,
) -> None:
    """``?q=資料`` returns only the courses whose name contains 資料."""
    _make_course(teacher_csie, "CS001", "資料結構", period=3)
    _make_course(teacher_csie, "CS002", "演算法", period=4)
    _make_course(teacher_math, "MA001", "資料分析", period=5)

    response = Client().get("/search/?q=資料")
    assert response.status_code == 200
    codes = {c.code for c in response.context["results"]}
    assert codes == {"CS001", "MA001"}


def test_q_filter_matches_course_code(teacher_csie: TeacherRecord) -> None:
    """A course code substring also passes the q filter."""
    _make_course(teacher_csie, "CSC1234", "Random", period=3)
    _make_course(teacher_csie, "MATH9999", "Other", period=4)

    response = Client().get("/search/?q=CSC")
    codes = {c.code for c in response.context["results"]}
    assert codes == {"CSC1234"}


def test_q_filter_matches_teacher_name(teacher_csie: TeacherRecord) -> None:
    """Teacher name substring matches via the case-insensitive haystack."""
    _make_course(teacher_csie, "Z001", "Pass1", period=3)
    _make_course(teacher_csie, "Z002", "Pass2", period=4)
    # Different teacher → excluded.
    other = TeacherRecord.objects.create(
        name="陳教授",
        email="chen-wire@ntnu.edu.tw",
        department="EE",
        title="教授",
    )
    _make_course(other, "Z003", "Skip", period=5)

    response = Client().get("/search/?q=林教授")
    codes = {c.code for c in response.context["results"]}
    assert codes == {"Z001", "Z002"}


def test_q_filter_empty_query_returns_everything(
    teacher_csie: TeacherRecord,
) -> None:
    """Whitespace-only ``?q=`` must not filter the catalog down."""
    _make_course(teacher_csie, "QA1", "Course A", period=3)
    _make_course(teacher_csie, "QA2", "Course B", period=4)

    response = Client().get("/search/?q=   ")
    assert response.status_code == 200
    assert response.context["page_obj"].paginator.count == 2


def test_q_filter_no_match_returns_empty(teacher_csie: TeacherRecord) -> None:
    """A keyword nothing matches must surface as a 0-row page."""
    _make_course(teacher_csie, "NM1", "Foo", period=3)
    response = Client().get("/search/?q=完全不存在的關鍵字XXXX")
    assert response.context["page_obj"].paginator.count == 0


def test_sort_by_code_ascending(teacher_csie: TeacherRecord) -> None:
    """``?sort=code`` returns the rows in lexicographic ascending order."""
    _make_course(teacher_csie, "SR03", "Three", period=3)
    _make_course(teacher_csie, "SR01", "One", period=4)
    _make_course(teacher_csie, "SR02", "Two", period=5)

    response = Client().get("/search/?sort=code")
    codes = [c.code for c in response.context["page_obj"].object_list]
    assert codes == ["SR01", "SR02", "SR03"]
    assert response.context["sort_key"] == "code"


def test_sort_by_enrolled_descending(teacher_csie: TeacherRecord) -> None:
    """``?sort=enrolled`` orders descending by the live enrolment count."""
    low = _make_course(teacher_csie, "EN1", "Low", period=3)
    mid = _make_course(teacher_csie, "EN2", "Mid", period=4)
    high = _make_course(teacher_csie, "EN3", "High", period=5)

    # Seed enrolment rows so the annotation reports >0 per course.
    def _enrol(course: CourseRecord, n: int) -> None:
        for i in range(n):
            student = StudentRecord.objects.create(
                student_id=f"S{course.code}{i}",
                name=f"Student {i}",
                department="CSIE",
                grade=3,
                school="ntnu",
            )
            StudentCourseEnrollmentRecord.objects.create(
                student=student,
                course=course,
                # 人數 is a current-term count (it is shown against the
                # per-term capacity), so the rows have to carry the term.
                semester=current_semester.CODE,
                status=StudentCourseEnrollmentRecord.Status.ENROLLED,
            )

    _enrol(low, 1)
    _enrol(mid, 3)
    _enrol(high, 5)

    response = Client().get("/search/?sort=enrolled")
    codes = [c.code for c in response.context["page_obj"].object_list]
    # Highest enrolment first, lowest last.
    assert codes[0] == "EN3"
    assert codes[-1] == "EN1"


def test_sort_unknown_key_falls_back_to_rating(
    teacher_csie: TeacherRecord,
) -> None:
    """A bogus ``?sort=`` value must not 500 and must select rating."""
    _make_course(teacher_csie, "FB1", "Fallback A", period=3)
    response = Client().get("/search/?sort=does-not-exist")
    assert response.status_code == 200
    assert response.context["sort_key"] == "rating"


def test_department_filter_via_offering_join(
    teacher_csie: TeacherRecord,
) -> None:
    """``?department=通識`` returns courses whose CourseOffering carries
    the literal dept string, not the legacy ``general`` alias."""
    rec = _make_course(teacher_csie, "GEN001", "通識課程", period=3)
    CourseOffering.objects.create(
        school="ntnu",
        year=113,
        term=1,
        serial_number="0050",
        course_code=rec.code,
        name=rec.name,
        department="通識",
        credits=rec.credits,
        category="elective",
    )
    # A bystander row that doesn't carry 通識 — must be excluded.
    _make_course(teacher_csie, "OTHER1", "其他", period=4)

    response = Client().get("/search/?department=通識")
    codes = {c.code for c in response.context["results"]}
    assert "GEN001" in codes
    assert "OTHER1" not in codes


def test_q_and_chip_filter_compose(
    teacher_csie: TeacherRecord, teacher_math: TeacherRecord,
) -> None:
    """A keyword + dept chip must intersect, not union."""
    _make_course(teacher_csie, "CMP1", "資料結構", period=3)
    _make_course(teacher_csie, "CMP2", "演算法", period=4)
    _make_course(teacher_math, "CMP3", "資料分析", period=5)

    # Filter to CSIE department AND 資料 keyword.
    response = Client().get("/search/?q=資料&department=CSIE")
    codes = {c.code for c in response.context["results"]}
    assert codes == {"CMP1"}


def test_q_value_persists_in_context(teacher_csie: TeacherRecord) -> None:
    """The view echoes the trimmed query back so the template can
    pre-populate the input value attribute."""
    _make_course(teacher_csie, "ECHO1", "Echo Course", period=3)
    response = Client().get("/search/?q=  hello  ")
    assert response.context["q"] == "hello"


def test_sort_label_exposed_in_context(teacher_csie: TeacherRecord) -> None:
    """The view surfaces the human-readable sort label for the toggle."""
    _make_course(teacher_csie, "L1", "Label", period=3)
    response = Client().get("/search/?sort=enrolled")
    assert response.context["sort_key"] == "enrolled"
    assert "修課人數" in response.context["sort_label"]
