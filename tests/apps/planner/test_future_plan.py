"""UC-9 — FuturePlanRecord persistence + FuturePlanSaveView contract.

Pins the cross-semester planner save endpoint to:

  - Reject anonymous traffic with HTTP 403 (no orphan plan rows).
  - Validate request bodies (unknown course codes, duplicate placements,
    read-only past-semester writes all 400).
  - Upsert the OneToOneField so calling the endpoint twice in a row
    replaces the previous plan in place rather than creating a duplicate.

Plus the GET-side: ``FuturePlannerView`` must hydrate the saved plan
into its ``planner_payload`` JSON so a reload of /planner/future/
re-renders the user's most recent drag-and-drop layout.
"""
from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from apps.core.models import (
    CourseRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.planner.models import FuturePlanRecord

pytestmark = pytest.mark.django_db


def _make_student(*, grade: int = 2, sid: str = "41143203s") -> StudentRecord:
    return StudentRecord.objects.create(
        student_id=sid,
        name="測試學生",
        department="CSIE",
        grade=grade,
    )


def _make_course(code: str, name: str = "Test Course") -> CourseRecord:
    teacher, _ = TeacherRecord.objects.get_or_create(
        email=f"t-{code.lower()}@scraped.ntnu.edu.tw",
        defaults={"name": "T", "department": "CSIE"},
    )
    return CourseRecord.objects.create(
        code=code,
        name=name,
        credits=3,
        category="elective",
        teacher=teacher,
    )


def _login(client, student: StudentRecord) -> User:
    user = User.objects.create_user(
        username=student.student_id, password="demo1234",
    )
    client.force_login(user)
    return user


def test_save_rejects_anonymous_with_403(client):
    _make_course("CSIE3220")
    url = reverse("planner:future-save")
    response = client.post(
        url,
        data=json.dumps({"plan": {"5": ["CSIE3220"]}}),
        content_type="application/json",
    )
    assert response.status_code == 403
    payload = response.json()
    assert payload["ok"] is False
    assert FuturePlanRecord.objects.count() == 0


def test_save_creates_record_for_authenticated_student(client):
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220", "演算法")
    _make_course("MATH2010", "離散數學")

    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({
            "plan": {
                "5": ["CSIE3220", "MATH2010"],
            },
        }),
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["ok"] is True
    assert "saved_at" in body

    record = FuturePlanRecord.objects.get(student=student)
    assert record.plan == {"5": ["CSIE3220", "MATH2010"]}


def test_save_updates_existing_record_in_place(client):
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")
    _make_course("MATH2010")

    FuturePlanRecord.objects.create(
        student=student, plan={"5": ["CSIE3220"]},
    )
    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({"plan": {"5": ["MATH2010"]}}),
        content_type="application/json",
    )
    assert response.status_code == 200

    assert FuturePlanRecord.objects.count() == 1
    record = FuturePlanRecord.objects.get(student=student)
    assert record.plan == {"5": ["MATH2010"]}


def test_save_rejects_unknown_course_code(client):
    student = _make_student(grade=2)
    _login(client, student)

    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({"plan": {"5": ["NOSUCH101"]}}),
        content_type="application/json",
    )
    assert response.status_code == 400
    body = response.json()
    assert body["ok"] is False
    assert "NOSUCH101" in body["error"]
    assert FuturePlanRecord.objects.count() == 0


def test_save_rejects_duplicate_placement_across_semesters(client):
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")

    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({
            "plan": {
                "5": ["CSIE3220"],
                "6": ["CSIE3220"],
            },
        }),
        content_type="application/json",
    )
    assert response.status_code == 400
    body = response.json()
    assert body["ok"] is False
    assert "CSIE3220" in body["error"]


def test_save_rejects_placement_into_past_semester(client):
    # Grade-2 student: past = idx 0..2, current = idx 3, editable = 4..7.
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")

    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({"plan": {"2": ["CSIE3220"]}}),
        content_type="application/json",
    )
    assert response.status_code == 400
    body = response.json()
    assert body["ok"] is False
    assert "read-only" in body["error"]


def test_future_plan_view_loads_saved_plan_into_payload(client):
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220", "演算法")
    FuturePlanRecord.objects.create(
        student=student, plan={"5": ["CSIE3220"]},
    )

    response = client.get(reverse("planner:future"))
    assert response.status_code == 200
    payload = json.loads(response.context["planner_payload"])
    sem_5 = payload["current_plan"]["5"]
    codes = [c["code"] for c in sem_5]
    assert "CSIE3220" in codes
    # Save endpoint URL is exposed so the JS knows where to POST.
    assert payload["save_url"].endswith("/planner/future/save/")
    # Editable keys cover only future semesters.
    assert "5" in payload["editable_keys"]
    assert "0" not in payload["editable_keys"]


def test_recommended_courses_excluded_from_tray_if_already_placed(client):
    student = _make_student(grade=2)
    _login(client, student)
    placed = _make_course("CSIE3220", "演算法")
    # Make this course a "graduation gap" so it appears in predictions.
    # We just need the saved plan to contain it; the view dedupes.
    FuturePlanRecord.objects.create(
        student=student, plan={"5": [placed.code]},
    )
    # Seed extra courses so the recommendation pool isn't empty.
    for code in ("CSIE3001", "CSIE3002", "CSIE3003"):
        _make_course(code, f"Course {code}")

    response = client.get(reverse("planner:future"))
    payload = json.loads(response.context["planner_payload"])
    tray_codes = {p["code"] for p in payload["predictions"]}
    assert placed.code not in tray_codes
