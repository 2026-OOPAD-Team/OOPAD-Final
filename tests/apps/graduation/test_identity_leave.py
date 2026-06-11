"""UC-6 — IdentityLeaveView detaches a joined identity.

Mirror of test_identity_join: the dashboard previously offered no way
to remove a joined 身分別 (tester report). Removal is POST-only,
login-gated, idempotent, works for program identities too (joined via
the 學程推薦 page), and redirects back with a ``?left=`` banner.
"""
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


def _minor(code: str = "MATH-MINOR") -> GraduationRequirementRecord:
    return GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MINOR,
        code=code, name="數學輔系", academic_year=113,
        total_required_credits=20,
    )


def _program(code: str = "AI-PROG") -> GraduationRequirementRecord:
    return GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
        code=code, name="AI 學程", academic_year=113,
        total_required_credits=9,
    )


def _student_logged_in(client: Client) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="il001", name="移除學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def test_leave_removes_identity_and_redirects_with_banner(client):
    minor = _minor()
    student = _student_logged_in(client)
    StudentIdentityRecord.objects.create(student=student, requirement=minor)

    response = client.post(
        reverse("graduation:identity-leave"), {"requirement_code": minor.code},
    )
    assert response.status_code == 302
    assert "left=" in response["Location"]
    assert response["Location"].startswith(reverse("graduation:dashboard"))
    assert not StudentIdentityRecord.objects.filter(
        student=student, requirement=minor,
    ).exists()


def test_leave_is_idempotent(client):
    minor = _minor()
    _student_logged_in(client)
    # Never joined — leaving must still 302 cleanly, not error.
    response = client.post(
        reverse("graduation:identity-leave"), {"requirement_code": minor.code},
    )
    assert response.status_code == 302


def test_leave_works_for_program_identities(client):
    program = _program()
    student = _student_logged_in(client)
    StudentIdentityRecord.objects.create(student=student, requirement=program)

    response = client.post(
        reverse("graduation:identity-leave"),
        {"requirement_code": program.code},
    )
    assert response.status_code == 302
    assert not StudentIdentityRecord.objects.filter(
        student=student, requirement=program,
    ).exists()


def test_leave_anonymous_redirects_to_login(client):
    minor = _minor()
    response = client.post(
        reverse("graduation:identity-leave"), {"requirement_code": minor.code},
    )
    assert response.status_code == 302
    assert reverse("core:login") in response["Location"]


def test_leave_unknown_code_404s(client):
    _student_logged_in(client)
    response = client.post(
        reverse("graduation:identity-leave"), {"requirement_code": "NOPE"},
    )
    assert response.status_code == 404


def test_get_redirects_to_dashboard(client):
    response = client.get(reverse("graduation:identity-leave"))
    assert response.status_code == 302
    assert response["Location"] == reverse("graduation:dashboard")


def test_dashboard_renders_remove_button_for_joined_identity(client):
    minor = _minor()
    student = _student_logged_in(client)
    StudentIdentityRecord.objects.create(student=student, requirement=minor)

    response = client.get(reverse("graduation:dashboard"))
    content = response.content.decode("utf-8")
    assert reverse("graduation:identity-leave") in content
    assert f'name="requirement_code" value="{minor.code}"' in content
    assert "移除" in content


def test_dashboard_left_banner(client):
    _student_logged_in(client)
    response = client.get(
        reverse("graduation:dashboard"), {"left": "數學輔系"},
    )
    content = response.content.decode("utf-8")
    assert "已移除「數學輔系」身分別" in content
