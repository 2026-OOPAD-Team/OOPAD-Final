"""BatchAddView pagination — 30 rows per page, totals over the full set.

The unpaginated page rendered every addable course at once (~34000px
tall on production). These tests pin the Paginator contract: page size,
slice boundaries, junk/out-of-range clamping via ``get_page``, and the
header totals (顯示 X 門可加入課程) staying full-set on every page.
"""
from __future__ import annotations

from urllib.parse import parse_qsl, urlsplit

import pytest
from bs4 import BeautifulSoup
from django.urls import reverse

from apps.core import semester as current_semester
from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.planner.models import CandidatePoolRecord

pytestmark = pytest.mark.django_db

ADDABLE_TOTAL = 65  # 3 pages at 30/page: 30 + 30 + 5


def _batch_add_url() -> str:
    return reverse("planner:batch-add")


def _seed_catalog() -> StudentRecord:
    """Seed a student plus ADDABLE_TOTAL addable courses.

    The student is enrolled in AAA0000 (Mon period 1), which is
    therefore excluded from the addable list. TST0001 reuses that
    timeslot so exactly one addable row is a conflict; the rest use
    periods >= 2 and never clash.
    """
    teacher = TeacherRecord.objects.create(
        name="林教授", email="batch@example.edu", department="CSIE", title="教授",
    )
    student = StudentRecord.objects.create(
        student_id="ba001", name="批次學生", department="CSIE", grade=2,
    )
    enrolled = CourseRecord.objects.create(
        code="AAA0000", name="已選課程", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 1, "period": 1}], capacity=40,
    )
    # Scoped readers only count an enrollment that belongs to the term
    # being displayed; a literal semester silently stops excluding
    # AAA0000 the moment the term rolls.
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=enrolled, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    for i in range(1, ADDABLE_TOTAL + 1):
        if i == 1:
            timeslots = [{"day": 1, "period": 1}]  # clashes with AAA0000
        else:
            timeslots = [{"day": (i % 5) + 1, "period": (i % 10) + 2}]
        CourseRecord.objects.create(
            code=f"TST{i:04d}", name=f"測試課程{i}", credits=2,
            teacher=teacher, category="elective",
            timeslots=timeslots, capacity=50,
        )
    return student


def _page_codes(response) -> list[str]:
    return [row["code"] for row in response.context["page_obj"]]


def test_first_page_holds_30_rows(client) -> None:
    _seed_catalog()
    response = client.get(_batch_add_url())
    assert response.status_code == 200
    page_obj = response.context["page_obj"]
    assert page_obj.number == 1
    assert len(page_obj) == 30
    assert _page_codes(response) == [f"TST{i:04d}" for i in range(1, 31)]


def test_page_2_returns_next_slice(client) -> None:
    _seed_catalog()
    response = client.get(_batch_add_url(), {"page": "2"})
    assert response.status_code == 200
    assert response.context["page_obj"].number == 2
    assert _page_codes(response) == [f"TST{i:04d}" for i in range(31, 61)]


def test_out_of_range_page_clamps_to_last(client) -> None:
    _seed_catalog()
    response = client.get(_batch_add_url(), {"page": "9999"})
    assert response.status_code == 200
    page_obj = response.context["page_obj"]
    assert page_obj.number == page_obj.paginator.num_pages == 3
    assert _page_codes(response) == [f"TST{i:04d}" for i in range(61, 66)]


def test_junk_page_param_clamps_to_first(client) -> None:
    _seed_catalog()
    response = client.get(_batch_add_url(), {"page": "not-a-number"})
    assert response.status_code == 200
    assert response.context["page_obj"].number == 1
    assert len(response.context["page_obj"]) == 30


def test_header_totals_cover_full_set_on_every_page(client) -> None:
    """總數 / 不衝堂數 must stay full-set even on a 5-row last page."""
    _seed_catalog()
    for page in ("1", "2", "3"):
        response = client.get(_batch_add_url(), {"page": page})
        assert response.context["total_count"] == ADDABLE_TOTAL
        # TST0001 clashes with the enrolled AAA0000 slot.
        assert response.context["non_conflict_count"] == ADDABLE_TOTAL - 1


def test_enroll_form_next_field_carries_current_page(client) -> None:
    """直接選課 from page N must redirect back to page N, not page 1."""
    _seed_catalog()
    response = client.get(_batch_add_url(), {"page": "2"})
    content = response.content.decode("utf-8")
    assert f'name="next" value="{_batch_add_url()}?page=2"' in content


def test_enroll_form_next_field_is_bare_url_on_page_1(client) -> None:
    _seed_catalog()
    response = client.get(_batch_add_url())
    content = response.content.decode("utf-8")
    assert f'name="next" value="{_batch_add_url()}"' in content
    assert "?page=1" not in content


def test_conflicting_row_keeps_candidate_button(client) -> None:
    """衝堂 hides 直接選課 (the enroll endpoint would 409) but keeps
    加入候選 — the candidate pool exists to compare arrangements,
    including ones that swap out the conflicting enrolled course."""
    _seed_catalog()
    response = client.get(_batch_add_url())
    content = response.content.decode("utf-8")
    # TST0001 clashes with the enrolled AAA0000 slot: only the
    # candidate-add form carries its code (the enroll form is hidden).
    assert content.count('name="course_code" value="TST0001"') == 1
    # A non-conflicting row keeps both forms (enroll + candidate-add).
    assert content.count('name="course_code" value="TST0002"') == 2


def test_candidate_button_is_post_form_not_deep_link(client) -> None:
    """加入候選 must POST to planner:candidate-add — the old
    ?slot=g1:<code> deep link navigated away to /planner/ and the pool
    was lost when the redirect chain was abandoned."""
    _seed_catalog()
    response = client.get(_batch_add_url())
    content = response.content.decode("utf-8")
    assert 'action="/planner/candidates/add/"' in content
    assert "加入候選" in content
    assert "?slot=g1:" not in content


def test_conflicting_candidate_lands_in_pool(client) -> None:
    """POSTing 加入候選 must register even a conflicting course as a
    candidate (CandidateAddView only validates the code exists, not
    timetable conflicts)."""
    _seed_catalog()
    # TST0001 clashes with the enrolled AAA0000 slot.
    response = client.post(
        reverse("planner:candidate-add"),
        {"course_code": "TST0001", "next": _batch_add_url()},
    )
    assert response.status_code == 302
    response = client.get(reverse("planner:planner"))
    # The added course lands in its own generated group, so look it up by
    # the code it carries rather than the retired shared "g1" bucket.
    codes = [
        c
        for b in response.context["candidate_buckets"]
        for c in b["candidates"]
    ]
    assert "TST0001" in codes


def test_candidate_form_next_field_carries_current_page(client) -> None:
    """加入候選 from page N must round-trip back to page N — the form
    mirrors the 直接選課 next field, so page 2 renders two next inputs
    per row pointing at ?page=2 (one per form)."""
    _seed_catalog()
    response = client.get(_batch_add_url(), {"page": "2"})
    content = response.content.decode("utf-8")
    expected = f'name="next" value="{_batch_add_url()}?page=2"'
    # 30 rows × (enroll + candidate-add) forms.
    assert content.count(expected) == 60


def test_candidate_form_post_adds_and_redirects_back_to_page(client) -> None:
    """POSTing the form's data adds to the pool and 302s back to the
    originating page — ?page intact, single ``?``, banner param
    appended."""
    student = _seed_catalog()
    next_url = f"{_batch_add_url()}?page=2"
    response = client.post(
        reverse("planner:candidate-add"),
        {"course_code": "TST0031", "next": next_url},
    )
    assert response.status_code == 302
    location = response["Location"]
    assert urlsplit(location).path == _batch_add_url()
    assert location.count("?") == 1
    query = dict(parse_qsl(urlsplit(location).query))
    assert query["page"] == "2"
    assert query["candidate_added"] == "TST0031"
    record = CandidatePoolRecord.objects.get(student=student)
    assert "TST0031" in [e["code"] for e in record.entries]


def test_batch_add_renders_candidate_banners(client) -> None:
    _seed_catalog()
    response = client.get(_batch_add_url(), {"candidate_added": "TST0002"})
    content = response.content.decode("utf-8")
    assert "已將 TST0002 加入候選池" in content
    assert 'href="/planner/"' in content
    response = client.get(
        _batch_add_url(), {"candidate_error": "未知課程代碼: NOSUCH"},
    )
    assert "未知課程代碼: NOSUCH" in response.content.decode("utf-8")


# ---------------------------------------------------------------------------
# Multi-select batch UI: a checkbox per row plus a single "批次加入候選"
# action that posts every checked code to the shared batch-add endpoint.
# The checkboxes must not be nested inside the existing per-row 直接選課 /
# 加入候選 forms (HTML forbids nested <form>), so this pins the markup
# shape rather than the (untestable without a JS runtime) fetch behaviour.
# ---------------------------------------------------------------------------


def test_page_renders_a_checkbox_per_row(client) -> None:
    _seed_catalog()
    response = client.get(_batch_add_url())
    content = response.content.decode("utf-8")
    assert content.count('class="batch-course-checkbox" data-code="TST0001"') == 1
    assert content.count('class="batch-course-checkbox" data-code="TST0002"') == 1
    # 30 rows on page 1. Anchored on the class attribute (not the bare
    # class name) so the inline JS's own references to the class don't
    # inflate the count.
    assert content.count('class="batch-course-checkbox"') == 30


def test_page_renders_batch_select_bar_targeting_shared_endpoint(client) -> None:
    """The batch-select bar's submit button must point (via the bar's data
    attribute) at the shared candidate-batch-add endpoint, not a bespoke
    one — this is the same JSON endpoint CandidateBatchAddView backs."""
    _seed_catalog()
    response = client.get(_batch_add_url())
    content = response.content.decode("utf-8")
    assert 'id="batch-select-bar"' in content
    assert f'data-batch-add-url="{reverse("planner:candidate-batch-add")}"' in content
    assert 'id="batch-select-submit"' in content
    assert "批次加入候選" in content
    # Disabled until something is checked (empty-selection state).
    assert '<button\n      type="button"\n      id="batch-select-submit"' in content
    assert "disabled" in content


def test_checkboxes_are_not_nested_inside_per_row_forms(client) -> None:
    """The checkbox column must sit outside the two per-row <form> blocks:
    nesting a <form> (or form-like control meant to be posted as a batch)
    inside another <form> is invalid HTML and would confuse browsers about
    which submit fires. Parse the actual DOM (not a substring/index check,
    which can't tell "before this form opens" apart from "inside a form
    that opened earlier") and assert the checkbox has no <form> ancestor
    at all.
    """
    _seed_catalog()
    response = client.get(_batch_add_url())
    content = response.content.decode("utf-8")
    soup = BeautifulSoup(content, "html.parser")
    checkbox = soup.find("input", attrs={"data-code": "TST0002"})
    assert checkbox is not None
    assert checkbox.find_parent("form") is None


def test_page_explains_relationship_to_course_search(client) -> None:
    """F23 honesty fix: the batch page must not read as a silent reskin of
    course search — it should say what's different (multi-select) and
    link to search for the single-course flow."""
    _seed_catalog()
    response = client.get(_batch_add_url())
    content = response.content.decode("utf-8")
    assert reverse("courses:search") in content
    assert "勾選多門課" in content


# ---------------------------------------------------------------------------
# already_codes must match EnrollView's active_statuses (PLANNED/ENROLLED
# only), not every StudentCourseEnrollmentRecord regardless of status. A
# course the student DROPPED is fair game again on the search page and via
# 直接選課 — the batch page hid it entirely, which is the F23 status bug.
# ---------------------------------------------------------------------------


def test_dropped_course_reappears_in_addable_list(client) -> None:
    """A previously-DROPPED course must still show up as addable — dropping
    a course is not a permanent exclusion, and the search page / EnrollView
    both let the student re-add it directly."""
    student = _seed_catalog()
    course = CourseRecord.objects.get(code="TST0002")
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.DROPPED,
    )
    response = client.get(_batch_add_url())
    codes = [row["code"] for row in response.context["rows"]]
    assert "TST0002" in codes


@pytest.mark.parametrize(
    "status",
    [
        StudentCourseEnrollmentRecord.Status.PLANNED,
        StudentCourseEnrollmentRecord.Status.ENROLLED,
    ],
)
def test_planned_or_enrolled_course_stays_excluded(client, status) -> None:
    """PLANNED/ENROLLED rows must still exclude the course — this pins the
    behaviour EnrollView's ``active_statuses`` already enforces, so the two
    views keep agreeing on what counts as "already on the schedule"."""
    student = _seed_catalog()
    course = CourseRecord.objects.get(code="TST0003")
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester=current_semester.CODE,
        status=status,
    )
    response = client.get(_batch_add_url())
    codes = [row["code"] for row in response.context["rows"]]
    assert "TST0003" not in codes


def test_completed_course_reappears_in_addable_list(client) -> None:
    """A COMPLETED (past-semester) course is also not an active pick and
    must be addable again, same as DROPPED."""
    student = _seed_catalog()
    course = CourseRecord.objects.get(code="TST0004")
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
    )
    response = client.get(_batch_add_url())
    codes = [row["code"] for row in response.context["rows"]]
    assert "TST0004" in codes
