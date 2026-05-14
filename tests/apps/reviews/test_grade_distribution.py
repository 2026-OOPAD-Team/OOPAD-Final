"""UC-12: GradeDistributionRecord ORM + CourseDetailView tests.

These hit the DB (pytest.mark.django_db).
They will FAIL until CourseDetailView is wired to query GradeDistributionRecord.
"""
import json

import pytest
from django.test import Client

from apps.core.models import CourseRecord, TeacherRecord
from apps.reviews.models import GradeDistributionRecord

pytestmark = pytest.mark.django_db


# ── fixtures ─────────────────────────────────────────────────────────────────

@pytest.fixture
def teacher():
    return TeacherRecord.objects.create(
        name="林軒田", email="lin@ntnu.edu.tw", department="CSIE", title="教授"
    )


@pytest.fixture
def course(teacher):
    return CourseRecord.objects.create(
        code="CSIE2030", name="資料結構", credits=3,
        teacher=teacher, category="required",
        prereq_codes=[], timeslots=[],
    )


@pytest.fixture
def dist_113_1(course):
    return GradeDistributionRecord.objects.create(
        course=course, year="113-1",
        a_plus_rate=0.32, a_rate=0.28, b_rate=0.25, c_or_lower_rate=0.15,
    )


@pytest.fixture
def dist_112_2(course):
    return GradeDistributionRecord.objects.create(
        course=course, year="112-2",
        a_plus_rate=0.24, a_rate=0.30, b_rate=0.28, c_or_lower_rate=0.18,
    )


# ── ORM model tests ───────────────────────────────────────────────────────────

def test_grade_distribution_record_saves_and_fetches(course) -> None:
    GradeDistributionRecord.objects.create(
        course=course, year="113-1",
        a_plus_rate=0.32, a_rate=0.28, b_rate=0.25, c_or_lower_rate=0.15,
    )
    fetched = GradeDistributionRecord.objects.get(course=course, year="113-1")
    assert fetched.a_plus_rate == 0.32
    assert fetched.c_or_lower_rate == 0.15


def test_grade_distribution_record_str(dist_113_1) -> None:
    assert "CSIE2030" in str(dist_113_1)
    assert "113-1" in str(dist_113_1)


def test_multiple_years_linked_to_same_course(course, dist_113_1, dist_112_2) -> None:
    qs = GradeDistributionRecord.objects.filter(course=course)
    assert qs.count() == 2


def test_deleting_course_cascades_to_distributions(course, dist_113_1) -> None:
    course.delete()
    assert GradeDistributionRecord.objects.count() == 0


# ── CourseDetailView tests ────────────────────────────────────────────────────

def test_detail_view_returns_200(course) -> None:
    client = Client()
    response = client.get(f"/reviews/{course.code}/")
    assert response.status_code == 200


def test_detail_view_passes_course_to_context(course) -> None:
    client = Client()
    response = client.get(f"/reviews/{course.code}/")
    assert response.context["course"].code == "CSIE2030"


def test_detail_view_passes_dist_json_to_context(course, dist_113_1) -> None:
    client = Client()
    response = client.get(f"/reviews/{course.code}/")
    dist_json = response.context["dist_json"]
    data = json.loads(dist_json)
    assert "113-1" in data
    assert data["113-1"]["A+"] == 32


def test_detail_view_dist_json_empty_when_no_records(course) -> None:
    client = Client()
    response = client.get(f"/reviews/{course.code}/")
    dist_json = response.context["dist_json"]
    data = json.loads(dist_json)
    assert data == {}


def test_detail_view_includes_all_years(course, dist_113_1, dist_112_2) -> None:
    client = Client()
    response = client.get(f"/reviews/{course.code}/")
    data = json.loads(response.context["dist_json"])
    assert "113-1" in data
    assert "112-2" in data


def test_detail_view_404_for_unknown_course() -> None:
    client = Client()
    response = client.get("/reviews/FAKE9999/")
    assert response.status_code == 404
