"""UC-3 step 4 — VersionSaveView persists a combo as TimetableVersionRecord.

This endpoint is what makes the UC-3 → UC-4 → UC-5 chain real: before it
existed the React planner could only display combinations, compare always
fell back to synthesized plans, and the version-history page never had
more than one entry.
"""
from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.planner.models import TimetableVersionRecord

pytestmark = pytest.mark.django_db


def _student(sid: str = "41143203s") -> StudentRecord:
    return StudentRecord.objects.create(
        student_id=sid, name="測試學生", department="CSIE", grade=2,
    )


def _course(code: str) -> CourseRecord:
    teacher, _ = TeacherRecord.objects.get_or_create(
        email=f"t-{code.lower()}@ntnu.edu.tw",
        defaults={"name": "T", "department": "CSIE"},
    )
    return CourseRecord.objects.create(
        code=code, name=f"課程{code}", credits=3,
        category="elective", teacher=teacher,
        timeslots=[{"day": 1, "period": 3}],
    )


def _login(client: Client, student: StudentRecord) -> None:
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)


def _post(client: Client, body: dict):
    return client.post(
        reverse("planner:version-save"),
        data=json.dumps(body),
        content_type="application/json",
    )


def test_anonymous_is_rejected_403(client):
    _course("CSIE2030")
    response = _post(client, {"course_codes": ["CSIE2030"]})
    assert response.status_code == 403
    assert TimetableVersionRecord.objects.count() == 0


def test_first_save_creates_active_v1(client):
    student = _student()
    _login(client, student)
    _course("CSIE2030")
    _course("MATH2010")

    response = _post(client, {
        "name": "方案 1", "course_codes": ["CSIE2030", "MATH2010"],
    })
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["ok"] is True
    assert body["version_id"] == "v1"

    record = TimetableVersionRecord.objects.get(student=student)
    assert record.course_codes == ["CSIE2030", "MATH2010"]
    assert record.is_active is True
    assert record.name == "方案 1"
    assert record.semester  # stamped with the current semester


def test_second_save_is_v2_and_not_active(client):
    student = _student()
    _login(client, student)
    _course("CSIE2030")
    _course("MATH2010")

    _post(client, {"course_codes": ["CSIE2030"]})
    response = _post(client, {"course_codes": ["MATH2010"]})
    assert response.status_code == 200
    assert response.json()["version_id"] == "v2"

    v2 = TimetableVersionRecord.objects.get(student=student, version_id="v2")
    assert v2.is_active is False
    assert TimetableVersionRecord.objects.filter(student=student).count() == 2


def test_unknown_course_code_rejected(client):
    student = _student()
    _login(client, student)
    response = _post(client, {"course_codes": ["NOSUCH999"]})
    assert response.status_code == 400
    assert "NOSUCH999" in response.json()["error"]
    assert TimetableVersionRecord.objects.count() == 0


def test_empty_codes_rejected(client):
    student = _student()
    _login(client, student)
    response = _post(client, {"course_codes": []})
    assert response.status_code == 400


def test_duplicate_codes_are_deduped(client):
    student = _student()
    _login(client, student)
    _course("CSIE2030")
    response = _post(client, {
        "course_codes": ["CSIE2030", "CSIE2030"],
    })
    assert response.status_code == 200
    record = TimetableVersionRecord.objects.get(student=student)
    assert record.course_codes == ["CSIE2030"]


def test_default_name_when_omitted(client):
    student = _student()
    _login(client, student)
    _course("CSIE2030")
    _post(client, {"course_codes": ["CSIE2030"]})
    record = TimetableVersionRecord.objects.get(student=student)
    assert record.name == "方案 1"


def test_planner_payload_exposes_save_url(client):
    student = _student()
    _login(client, student)
    response = client.get(reverse("planner:planner"))
    assert response.status_code == 200
    payload = json.loads(response.context["planner_payload"])
    assert payload["save_version_url"].endswith("/planner/versions/save/")
    assert payload["my_schedules_url"].endswith("/planner/my/")
