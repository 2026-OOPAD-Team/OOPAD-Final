"""Regression tests for SearchView pagination + department/rating filters.

Pinned bugs covered:

  Bug 1 — ``/search/`` used to render every CourseRecord (13k+) into a
          single HTML response (~39 MB). Now caps at SEARCH_PAGE_SIZE
          via ``django.core.paginator.Paginator``.
  Bug 3 — department chips used to compare against legacy ``cs / math /
          general`` codes, so clicking ``CSIE`` returned 0 results
          against the real catalog. Now matches the literal string the
          chip emits.
  Bug 4 — ``RatingFilter`` excluded every unrated course because the
          rating service isn't wired in. New view-layer filter treats
          ``rating == 0`` as "unknown" and includes those courses.
"""
from __future__ import annotations

import pytest
from django.test import Client

from apps.core.models import (
    CourseOffering,
    CourseRecord,
    TeacherRecord,
)
from apps.courses.views import SEARCH_PAGE_SIZE

pytestmark = pytest.mark.django_db


@pytest.fixture
def teacher_csie() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授",
        email="lin-pag-csie@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )


@pytest.fixture
def teacher_math() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="王教授",
        email="wang-pag-math@ntnu.edu.tw",
        department="MATH",
        title="副教授",
    )


def _make_courses(teacher: TeacherRecord, prefix: str, n: int) -> list[CourseRecord]:
    """Bulk-create ``n`` CourseRecords with unique codes."""
    return [
        CourseRecord.objects.create(
            code=f"{prefix}{i:04d}",
            name=f"{prefix}測試課程 {i}",
            credits=3,
            teacher=teacher,
            category="elective",
            timeslots=[{"day": 1, "period": (i % 10) + 1}],
        )
        for i in range(n)
    ]


def test_search_returns_paginated_subset(teacher_csie: TeacherRecord) -> None:
    """``/search/`` must paginate; one page returns at most SEARCH_PAGE_SIZE."""
    _make_courses(teacher_csie, "PAG", SEARCH_PAGE_SIZE + 20)
    response = Client().get("/search/")
    assert response.status_code == 200
    page_obj = response.context["page_obj"]
    assert page_obj is not None
    assert len(page_obj.object_list) == SEARCH_PAGE_SIZE
    assert page_obj.paginator.count == SEARCH_PAGE_SIZE + 20


def test_search_page_two_returns_different_slice(teacher_csie: TeacherRecord) -> None:
    """Page 2 must show different courses than page 1."""
    _make_courses(teacher_csie, "PAGB", SEARCH_PAGE_SIZE + 10)
    client = Client()
    p1 = client.get("/search/").context["page_obj"]
    p2 = client.get("/search/?page=2").context["page_obj"]
    codes_1 = {c.code for c in p1.object_list}
    codes_2 = {c.code for c in p2.object_list}
    assert codes_1 != codes_2
    assert codes_1.isdisjoint(codes_2)
    assert p2.number == 2


def test_search_invalid_page_falls_back_to_first(teacher_csie: TeacherRecord) -> None:
    """Garbage ``?page=`` values should not 500 — Paginator clamps to page 1."""
    _make_courses(teacher_csie, "PAGC", 5)
    response = Client().get("/search/?page=not-a-number")
    assert response.status_code == 200
    assert response.context["page_obj"].number == 1


def test_search_department_filter_matches_literal_string(
    teacher_csie: TeacherRecord, teacher_math: TeacherRecord,
) -> None:
    """``?department=CSIE`` must include CSIE courses and exclude others.

    Pins Bug 3 of this PR — the chip emits the literal department
    string (``CSIE``, ``通識``, ``共同科``), not a legacy
    ``cs / math / general`` code.
    """
    _make_courses(teacher_csie, "CS", 3)
    _make_courses(teacher_math, "MA", 3)

    response = Client().get("/search/?department=CSIE")
    assert response.status_code == 200
    codes = {c.code for c in response.context["results"]}
    assert all(c.startswith("CS") for c in codes), codes
    assert response.context["page_obj"].paginator.count == 3


def test_search_department_filter_via_offering(teacher_csie: TeacherRecord) -> None:
    """Department match also works when only ``CourseOffering`` carries
    the department string — the view layer joins by ``course_code``."""
    rec = CourseRecord.objects.create(
        code="JOIN001",
        name="跨系課程",
        credits=2,
        teacher=teacher_csie,
        category="elective",
        timeslots=[{"day": 1, "period": 5}],
    )
    CourseOffering.objects.create(
        school="ntnu",
        year=113,
        term=1,
        serial_number="0001",
        course_code=rec.code,
        name=rec.name,
        department="通識",
        credits=rec.credits,
        category="elective",
    )
    response = Client().get("/search/?department=通識")
    assert response.status_code == 200
    codes = {c.code for c in response.context["results"]}
    assert "JOIN001" in codes


def test_search_min_rating_includes_zero_rated(
    teacher_csie: TeacherRecord,
) -> None:
    """``?min_rating=4`` must INCLUDE zero-rated courses.

    Pins Bug 4 — the rating service is not wired in, so every
    ``CourseRecord`` reports ``avg_rating == 0.0``. Strict ``>= 4.0``
    filtering would clear the entire result list. The view treats 0
    as "unknown" and keeps those rows.
    """
    _make_courses(teacher_csie, "RAT", 5)
    client = Client()
    baseline_count = client.get("/search/").context["page_obj"].paginator.count
    filtered_count = (
        client.get("/search/?min_rating=4").context["page_obj"].paginator.count
    )
    assert baseline_count == 5
    # Inclusive semantics: same number of results, since none have ratings.
    assert filtered_count == baseline_count


def test_search_filters_preserved_across_pages(teacher_csie: TeacherRecord) -> None:
    """``page_querystring`` must contain the active filters so pagination
    links don't drop them."""
    _make_courses(teacher_csie, "QSP", 60)
    response = Client().get("/search/?department=CSIE")
    assert response.status_code == 200
    qs = response.context["page_querystring"]
    assert "department=CSIE" in qs
    assert "page=" not in qs


def test_search_empty_result_set_returns_200(teacher_csie: TeacherRecord) -> None:
    """A department string with no matching courses returns an empty page,
    not a 500."""
    _make_courses(teacher_csie, "EMPT", 3)
    response = Client().get("/search/?department=完全不存在的系所")
    assert response.status_code == 200
    assert response.context["page_obj"].paginator.count == 0
