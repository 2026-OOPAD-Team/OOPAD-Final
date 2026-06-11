"""UC-8 加入規劃 — ProgramsView POST joins a student to a program."""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core.models import StudentRecord
from apps.graduation.models import (
    GraduationRequirementRecord,
    StudentIdentityRecord,
)

pytestmark = pytest.mark.django_db


def _program(code: str = "AI-PROG") -> GraduationRequirementRecord:
    return GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
        code=code, name="AI 學程", academic_year=113,
        total_required_credits=9,
    )


def _student_logged_in(client: Client) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="pj001", name="加入學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def test_join_creates_identity_and_redirects_with_banner(client):
    program = _program()
    student = _student_logged_in(client)
    response = client.post(
        reverse("graduation:programs"), {"program_code": program.code},
    )
    assert response.status_code == 302
    assert "joined=" in response["Location"]
    assert StudentIdentityRecord.objects.filter(
        student=student, requirement=program,
    ).exists()


def test_join_is_idempotent(client):
    program = _program()
    student = _student_logged_in(client)
    client.post(reverse("graduation:programs"), {"program_code": program.code})
    client.post(reverse("graduation:programs"), {"program_code": program.code})
    assert StudentIdentityRecord.objects.filter(
        student=student, requirement=program,
    ).count() == 1


def test_join_anonymous_redirects_to_login(client):
    program = _program()
    response = client.post(
        reverse("graduation:programs"), {"program_code": program.code},
    )
    assert response.status_code == 302
    assert "/login/" in response["Location"]
    assert StudentIdentityRecord.objects.count() == 0


def test_join_unknown_program_404(client):
    _student_logged_in(client)
    response = client.post(
        reverse("graduation:programs"), {"program_code": "NOSUCH"},
    )
    assert response.status_code == 404
