"""UC-9 future-planner catalog search endpoint.

The recommendation tray caps at 8 curriculum-derived chips, so
/planner/future/search/ lets the student pull any catalog course into
the tray (tester report: no search box on the page). These tests pin
the match fields, the result shape the front-end consumes, the result
cap, and the auth gate.
"""
from __future__ import annotations

import pytest
from django.urls import reverse

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord

pytestmark = pytest.mark.django_db


def _url() -> str:
    return reverse("planner:future-search")


def _seed() -> StudentRecord:
    teacher = TeacherRecord.objects.create(
        name="林教授", email="fs@example.edu", department="CSIE", title="教授",
    )
    student = StudentRecord.objects.create(
        student_id="fs001", name="搜尋學生", department="CSIE", grade=2,
    )
    CourseRecord.objects.create(
        code="CSU0042", name="線性代數", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 1, "period": 3}], capacity=50,
    )
    CourseRecord.objects.create(
        code="GEN0001", name="哲學概論", credits=2, teacher=teacher,
        category="ge", timeslots=[{"day": 2, "period": 5}], capacity=80,
    )
    return student


def test_search_matches_name_fragment(client) -> None:
    _seed()
    response = client.get(_url(), {"q": "線性"})
    assert response.status_code == 200
    results = response.json()["results"]
    assert [r["code"] for r in results] == ["CSU0042"]
    row = results[0]
    # The tray chip consumes these fields directly.
    for field in ("code", "name", "annotation", "credits", "category",
                  "prereqs", "teacher"):
        assert field in row
    assert row["credits"] == 3
    assert row["teacher"] == "林教授"


def test_search_matches_code_and_teacher(client) -> None:
    _seed()
    by_code = client.get(_url(), {"q": "GEN"}).json()["results"]
    assert [r["code"] for r in by_code] == ["GEN0001"]
    by_teacher = client.get(_url(), {"q": "林教授"}).json()["results"]
    assert {r["code"] for r in by_teacher} == {"CSU0042", "GEN0001"}


def test_search_caps_results(client) -> None:
    _seed()
    teacher = TeacherRecord.objects.get(email="fs@example.edu")
    for i in range(1, 16):
        CourseRecord.objects.create(
            code=f"CAP{i:04d}", name=f"上限課{i}", credits=2,
            teacher=teacher, category="elective",
            timeslots=[{"day": 3, "period": (i % 10) + 2}], capacity=30,
        )
    results = client.get(_url(), {"q": "CAP"}).json()["results"]
    assert len(results) == 12  # FutureCourseSearchView.MAX_RESULTS


def test_blank_query_returns_empty(client) -> None:
    _seed()
    assert client.get(_url()).json()["results"] == []
    assert client.get(_url(), {"q": "   "}).json()["results"] == []


def test_search_requires_a_student(client) -> None:
    # No StudentRecord rows → resolve helper returns None → 403.
    response = client.get(_url(), {"q": "線性"})
    assert response.status_code == 403
    assert response.json()["results"] == []
