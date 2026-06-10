"""UC-6 main-flow step 1 — IdentityJoinView attaches non-program identities."""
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
        student_id="ij001", name="身分學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def test_join_creates_identity_and_redirects_with_banner(client):
    minor = _minor()
    student = _student_logged_in(client)
    response = client.post(
        reverse("graduation:identity-join"), {"requirement_code": minor.code},
    )
    assert response.status_code == 302
    assert "joined=" in response["Location"]
    assert response["Location"].startswith(reverse("graduation:dashboard"))
    assert StudentIdentityRecord.objects.filter(
        student=student, requirement=minor,
    ).exists()


def test_join_is_idempotent(client):
    minor = _minor()
    student = _student_logged_in(client)
    client.post(reverse("graduation:identity-join"), {"requirement_code": minor.code})
    client.post(reverse("graduation:identity-join"), {"requirement_code": minor.code})
    assert StudentIdentityRecord.objects.filter(
        student=student, requirement=minor,
    ).count() == 1


def test_join_anonymous_redirects_to_login(client):
    minor = _minor()
    response = client.post(
        reverse("graduation:identity-join"), {"requirement_code": minor.code},
    )
    assert response.status_code == 302
    assert "/login/" in response["Location"]
    assert StudentIdentityRecord.objects.count() == 0


def test_get_redirects_to_dashboard(client):
    # A direct GET on the action URL must redirect, not 500: the view has
    # no template, so TemplateView.get would crash without the redirect.
    _student_logged_in(client)
    response = client.get(reverse("graduation:identity-join"))
    assert response.status_code == 302
    assert response["Location"] == reverse("graduation:dashboard")


def test_join_rejects_program_codes(client):
    # Programs join on the programs page; this endpoint must 404 for them.
    program = _program()
    _student_logged_in(client)
    response = client.post(
        reverse("graduation:identity-join"), {"requirement_code": program.code},
    )
    assert response.status_code == 404
    assert StudentIdentityRecord.objects.count() == 0


def test_dashboard_offers_unjoined_identity_rules(client):
    minor = _minor()
    _program()  # programs must not appear in the select
    _student_logged_in(client)
    response = client.get(reverse("graduation:dashboard"))
    content = response.content.decode()
    assert response.status_code == 200
    assert "設定身分別" in content
    assert minor.code in content
    assert "AI-PROG" not in content


def test_dashboard_hides_join_card_once_all_joined(client):
    minor = _minor()
    student = _student_logged_in(client)
    StudentIdentityRecord.objects.create(student=student, requirement=minor)
    response = client.get(reverse("graduation:dashboard"))
    assert "設定身分別" not in response.content.decode()
