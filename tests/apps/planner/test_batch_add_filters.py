"""BatchAddView 篩選 — the shared search dropdowns on batch-add.

批次加入候選池 reuses the UC-1 filter machinery
(``apply_catalog_filters`` / ``build_filter_selects``), so the same GET
params narrow the addable list, the header totals reflect the filtered
set, and pagination links / the 直接選課 ``next`` field keep the active
filters.
"""
from __future__ import annotations

import pytest
from django.urls import reverse

from apps.core import semester as current_semester
from apps.core.models import (
    CourseOffering,
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)

pytestmark = pytest.mark.django_db


def _url() -> str:
    return reverse("planner:batch-add")


def _row_codes(response) -> list[str]:
    return [row["code"] for row in response.context["rows"]]


def _seed(num_ge: int = 2) -> StudentRecord:
    """Student enrolled in AAA0000 plus a mixed addable catalog.

    Addable set: REQ0001 (required, 3 cr), ELE0001 (elective, 2 cr) and
    ``num_ge`` GE courses (2 cr each). None of them clash with the
    enrolled slot.
    """
    teacher = TeacherRecord.objects.create(
        name="林教授", email="bf@example.edu", department="CSIE", title="教授",
    )
    student = StudentRecord.objects.create(
        student_id="bf001", name="篩選學生", department="CSIE", grade=2,
    )
    enrolled = CourseRecord.objects.create(
        code="AAA0000", name="已選課程", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 1, "period": 1}], capacity=40,
    )
    # The already-enrolled row only excludes AAA0000 while it sits in the
    # term the page is scoped to, so it must follow the configured term
    # rather than a literal that goes stale at the next rollover.
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=enrolled, semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    CourseRecord.objects.create(
        code="REQ0001", name="必修課", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 2, "period": 3}], capacity=50,
    )
    CourseRecord.objects.create(
        code="ELE0001", name="選修課", credits=2, teacher=teacher,
        category="elective", timeslots=[{"day": 3, "period": 4}], capacity=50,
    )
    for i in range(1, num_ge + 1):
        CourseRecord.objects.create(
            code=f"GEC{i:04d}", name=f"通識課{i}", credits=2, teacher=teacher,
            category="ge", timeslots=[{"day": 4, "period": (i % 10) + 2}],
            capacity=50,
        )
    return student


def test_category_filter_narrows_rows_and_totals(client) -> None:
    _seed(num_ge=2)
    response = client.get(_url(), {"category": "ge"})
    assert response.status_code == 200
    assert _row_codes(response) == ["GEC0001", "GEC0002"]
    assert response.context["total_count"] == 2
    assert all(row["category"] == "通識" for row in response.context["rows"])


def test_credits_filter(client) -> None:
    _seed()
    response = client.get(_url(), {"credits": "3"})
    # AAA0000 is also 3 credits but already enrolled, so excluded.
    assert _row_codes(response) == ["REQ0001"]


def test_school_filter_maps_cross_rows(client) -> None:
    """cross-ntu surfaces only 校際臺大 offerings; ntnu excludes them."""
    _seed()
    teacher = TeacherRecord.objects.get(email="bf@example.edu")
    CourseRecord.objects.create(
        code="XNTU001", name="台大跨校課", credits=3, teacher=teacher,
        category="elective", timeslots=[{"day": 5, "period": 5}], capacity=30,
    )
    CourseOffering.objects.create(
        school="ntnu", year=114, term=2, serial_number="9001",
        course_code="XNTU001", name="台大跨校課",
        department="校際臺大（學）", credits=3, category="elective",
    )

    cross = client.get(_url(), {"school": "cross-ntu"})
    assert _row_codes(cross) == ["XNTU001"]

    ntnu = client.get(_url(), {"school": "ntnu"})
    assert "XNTU001" not in _row_codes(ntnu)
    assert "REQ0001" in _row_codes(ntnu)


def test_filter_dropdowns_render(client) -> None:
    _seed()
    response = client.get(_url())
    content = response.content.decode("utf-8")
    assert 'data-hot="filter-selects"' in content
    selects = response.context["filter_selects"]
    assert [sel["name"] for sel in selects] == [
        "department", "category", "credits", "min_rating",
        "min_a_plus_pct", "max_workload", "school",
    ]
    for sel in selects:
        assert f'name="{sel["name"]}"' in content


def test_next_field_and_pagination_carry_filters(client) -> None:
    """Filters survive both the 直接選課 redirect and page links."""
    _seed(num_ge=35)  # 37 GE+misc rows → 2 pages with category=ge
    response = client.get(_url(), {"category": "ge", "page": "2"})
    assert response.status_code == 200
    assert response.context["page_obj"].number == 2
    content = response.content.decode("utf-8")
    # The enroll form must send the student back to the filtered page 2.
    assert f'name="next" value="{_url()}?category=ge&amp;page=2"' in content
    # The 上一頁 link keeps the filter while changing pages.
    assert 'href="?category=ge&amp;page=1"' in content


def test_unfiltered_next_field_contract_unchanged(client) -> None:
    """Without filters the next field stays a bare URL on page 1."""
    _seed(num_ge=2)
    response = client.get(_url())
    content = response.content.decode("utf-8")
    assert f'name="next" value="{_url()}"' in content
    assert "?page=1" not in content
