"""BatchAddView pagination — 30 rows per page, totals over the full set.

The unpaginated page rendered every addable course at once (~34000px
tall on production). These tests pin the Paginator contract: page size,
slice boundaries, junk/out-of-range clamping via ``get_page``, and the
header totals (顯示 X 門可加入課程) staying full-set on every page.
"""
from __future__ import annotations

import pytest
from django.urls import reverse

from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)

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
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=enrolled, semester="114-2",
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
    # TST0001 clashes with the enrolled AAA0000 slot.
    assert "?slot=g1:TST0001" in content
    assert 'name="course_code" value="TST0001"' not in content
    # A non-conflicting row keeps both actions.
    assert "?slot=g1:TST0002" in content
    assert 'name="course_code" value="TST0002"' in content


def test_conflicting_candidate_lands_in_pool(client) -> None:
    """The 加入候選 deep link must actually register a conflicting
    course as a candidate (add_candidate only rejects on the NFR-3
    per-slot cap, not on timetable conflicts)."""
    _seed_catalog()
    response = client.get(reverse("planner:planner"), {"slot": "g1:TST0001"})
    assert response.status_code == 200
    bucket = next(
        b for b in response.context["candidate_buckets"] if b["id"] == "g1"
    )
    assert "TST0001" in bucket["candidates"]
