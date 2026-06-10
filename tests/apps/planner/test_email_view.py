"""Tests for EmailView (UC-15) — scraped-teacher placeholder email is
blanked so it doesn't render like a leftover variable."""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.planner.models import TimetableVersionRecord

pytestmark = pytest.mark.django_db


def _setup(client, *, teacher_email: str) -> str:
    student = StudentRecord.objects.create(
        student_id="s001", name="黃以謙", department="CSIE", grade=2,
    )
    teacher = TeacherRecord.objects.create(
        name="林教授", email=teacher_email, department="CSIE", title="教授",
    )
    course = CourseRecord.objects.create(
        code="CSIE2030", name="資料結構", credits=3,
        teacher=teacher, category="required",
        timeslots=[{"day": 1, "period": 3}],
    )
    version = TimetableVersionRecord.objects.create(
        student=student, version_id="v1", course_codes=[course.code],
    )
    user, _ = User.objects.get_or_create(username="s001")
    user.set_password("x")
    user.save()
    client.force_login(user)
    return version.version_id


def test_scraped_placeholder_email_is_blanked(client) -> None:
    vid = _setup(client, teacher_email="a1b2c3d4e5f6@scraped.ntnu.edu.tw")
    response = client.get(f"/planner/{vid}/email/")
    assert response.status_code == 200
    assert response.context["teacher_email"] == ""
    body = response.content.decode("utf-8")
    # The hash must not leak into the To: line.
    assert "scraped.ntnu.edu.tw" not in body
    assert "此教師未公開 email" in body


def test_real_email_is_shown(client) -> None:
    vid = _setup(client, teacher_email="lin@ntnu.edu.tw")
    response = client.get(f"/planner/{vid}/email/")
    assert response.status_code == 200
    assert response.context["teacher_email"] == "lin@ntnu.edu.tw"
    assert "lin@ntnu.edu.tw" in response.content.decode("utf-8")
