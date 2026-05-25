"""Pagination tests for UC-11 ReviewsFeedView.

Before pagination the feed iterated every CourseRecord (~13k rows after
the NTNU 113-1 catalog import) and produced a ~26 MB HTML response.
These tests pin the page-size contract and verify edge cases.
"""
from __future__ import annotations

import pytest

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.reviews.models import ReviewRecord
from apps.reviews.views import ReviewsFeedView

pytestmark = pytest.mark.django_db


def _seed_courses(n: int) -> None:
    """Create N CourseRecord rows with a shared teacher.

    Codes are zero-padded so the secondary sort by ``code`` is stable
    across SQLite / Postgres. Every course gets one ReviewRecord so it
    passes the default ``review_count > 0`` filter that the feed
    applies to keep unreviewed catalog noise off the landing page.
    """
    teacher = TeacherRecord.objects.create(
        name="林教授",
        email="lin@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )
    student = StudentRecord.objects.create(
        student_id="pag001",
        name="王同學",
        department="CSIE",
        grade=2,
    )
    CourseRecord.objects.bulk_create([
        CourseRecord(
            code=f"PAG{i:04d}",
            name=f"課程 {i}",
            credits=3,
            teacher=teacher,
            category="elective",
            timeslots=[{"day": 1, "period": 3}],
            capacity=60,
        )
        for i in range(n)
    ])
    courses = list(CourseRecord.objects.filter(code__startswith="PAG"))
    ReviewRecord.objects.bulk_create([
        ReviewRecord(
            course=c,
            author=student,
            semester="113-1",
            rating=4,
            teaching_quality=4,
            content_depth=4,
            workload=3,
            grading_sweetness=4,
            body="seeded for pagination test",
            is_anonymous=True,
        )
        for c in courses
    ])


def test_feed_default_returns_first_page_of_30(client) -> None:
    _seed_courses(75)
    response = client.get("/reviews/")
    assert response.status_code == 200

    page_obj = response.context["page_obj"]
    assert page_obj is not None
    assert page_obj.number == 1
    assert len(page_obj.object_list) == ReviewsFeedView.PAGE_SIZE == 30
    assert len(response.context["cards"]) == 30
    assert response.context["total_count"] == 75
    assert response.context["paginator"].num_pages == 3


def test_feed_page_two_returns_different_slice(client) -> None:
    _seed_courses(75)

    page1 = client.get("/reviews/")
    page2 = client.get("/reviews/?page=2")
    assert page2.status_code == 200

    codes1 = [c["code"] for c in page1.context["cards"]]
    codes2 = [c["code"] for c in page2.context["cards"]]

    assert codes1 != codes2
    # No overlap between consecutive pages.
    assert set(codes1).isdisjoint(set(codes2))
    assert page2.context["page_obj"].number == 2
    assert len(page2.context["cards"]) == 30


def test_feed_last_page_is_partial_when_count_is_not_a_multiple(client) -> None:
    _seed_courses(75)
    response = client.get("/reviews/?page=3")
    assert response.status_code == 200
    # 75 total, 30 per page → page 3 has 15.
    assert len(response.context["cards"]) == 15
    assert response.context["page_obj"].number == 3


def test_feed_out_of_range_page_falls_back_to_last_page(client) -> None:
    _seed_courses(45)
    response = client.get("/reviews/?page=999")
    assert response.status_code == 200
    # Must not 500. Should land on the last existing page (page 2 for 45 rows).
    assert response.context["page_obj"].number == response.context["paginator"].num_pages


def test_feed_non_integer_page_falls_back_to_first_page(client) -> None:
    _seed_courses(45)
    response = client.get("/reviews/?page=notanumber")
    assert response.status_code == 200
    assert response.context["page_obj"].number == 1


def test_feed_empty_catalog_still_renders_200(client) -> None:
    response = client.get("/reviews/")
    assert response.status_code == 200
    assert response.context["total_count"] == 0
    assert list(response.context["cards"]) == []


def test_feed_response_size_is_bounded(client) -> None:
    """Hard cap on response size — was 26 MB before pagination.

    With 30 cards per page, even with 200 seeded rows the rendered HTML
    should sit well under 200 KB.
    """
    _seed_courses(200)
    response = client.get("/reviews/")
    assert response.status_code == 200
    assert len(response.content) < 200_000, (
        f"feed response too large: {len(response.content)} bytes (expected <200 KB)"
    )
