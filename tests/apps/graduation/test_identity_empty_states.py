"""P15 — a student with no identity is not a stranger and not a teacher.

``dashboard.html`` and ``feasibility.html`` gated on
``request.user.is_authenticated and identity_progress`` and rendered
「請以學生身分登入後才能看到畢業建議」 plus 「目前帳號不是學生身分」 in the
else branch. ``identity_progress`` is empty for any authenticated student
who has not joined an identity yet, so the page told a logged-in student
to log in while the 設定身分別 form sat right below it. The most reachable
path is removing the last identity: the removal confirmation and the
not-a-student message then render together.

Three honest states, keyed by ``data-identity-state`` on the placeholder
card: ``anonymous`` / ``not-student`` / ``no-identity``.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core.models import StudentRecord
from apps.graduation.models import (
    GraduationRequirementRecord,
    RequirementRuleRecord,
    StudentIdentityRecord,
)

pytestmark = pytest.mark.django_db

IPHONE_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"

_LOGIN_COPY = "請以學生身分登入後才能看到畢業建議"
_NOT_STUDENT_COPY = "目前帳號不是學生身分"


def _major() -> GraduationRequirementRecord:
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-115", name="資訊工程學系（115）",
        academic_year=115, total_required_credits=128,
    )
    RequirementRuleRecord.objects.create(
        requirement=requirement, name="系必修課程",
        code_prefix="CSU", min_credits=15,
    )
    return requirement


def _student_without_identity(client: Client) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="p15a", name="尚未設定身分", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def _dashboard(client: Client, **extra) -> str:
    response = client.get(reverse("graduation:dashboard"), **extra)
    assert response.status_code == 200
    return response.content.decode()


def _feasibility(client: Client, **extra) -> str:
    response = client.get(reverse("graduation:feasibility"), **extra)
    assert response.status_code == 200
    return response.content.decode()


# ---------------------------------------------------------------------------
# State 3 — logged-in student, no identity yet
# ---------------------------------------------------------------------------


def test_dashboard_no_identity_state_is_not_a_login_prompt(client) -> None:
    _major()
    _student_without_identity(client)

    content = _dashboard(client)

    assert 'data-identity-state="no-identity"' in content
    assert _LOGIN_COPY not in content
    assert _NOT_STUDENT_COPY not in content


def test_dashboard_no_identity_state_points_at_the_join_form(client) -> None:
    _major()
    _student_without_identity(client)

    content = _dashboard(client)

    assert 'id="identity-join"' in content
    assert 'href="#identity-join"' in content


def test_dashboard_shows_total_credits_without_an_identity(client) -> None:
    # The 已修總學分 line was gated on identity_progress and vanished even
    # though the view had already computed it.
    _major()
    _student_without_identity(client)

    content = _dashboard(client)

    assert "已修總學分" in content


def test_feasibility_no_identity_state_is_not_a_login_prompt(client) -> None:
    _major()
    _student_without_identity(client)

    content = _feasibility(client)

    assert 'data-identity-state="no-identity"' in content
    assert _LOGIN_COPY not in content
    assert _NOT_STUDENT_COPY not in content


def test_removing_the_last_identity_lands_on_the_no_identity_state(client) -> None:
    requirement = _major()
    student = _student_without_identity(client)
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)

    response = client.post(
        reverse("graduation:identity-leave"),
        {"requirement_code": requirement.code},
    )
    assert response.status_code == 302

    content = client.get(response["Location"]).content.decode()
    # The removal confirmation and the not-a-student message used to render
    # on the same page.
    assert "已移除「資訊工程學系（115）」身分別" in content
    assert 'data-identity-state="no-identity"' in content
    assert _NOT_STUDENT_COPY not in content


# ---------------------------------------------------------------------------
# States 1 and 2 must stay intact
# ---------------------------------------------------------------------------


def test_anonymous_visitor_still_gets_the_login_state(client) -> None:
    _major()
    StudentRecord.objects.create(
        student_id="p15anon", name="別人的資料", department="CSIE", grade=2,
    )

    content = _dashboard(client)

    assert 'data-identity-state="anonymous"' in content
    assert _LOGIN_COPY in content
    assert _NOT_STUDENT_COPY not in content


def test_non_student_account_still_gets_the_not_student_state(client) -> None:
    # No StudentRecord rows at all, so the pytest fallback in
    # resolve_authenticated_student cannot hand this user someone's data.
    _major()
    user = User.objects.create_user(username="teacher@example.edu", password="x")
    client.force_login(user)

    content = _dashboard(client)

    assert 'data-identity-state="not-student"' in content
    assert _NOT_STUDENT_COPY in content
    assert _LOGIN_COPY not in content


def test_feasibility_anonymous_visitor_still_gets_the_login_state(client) -> None:
    _major()
    StudentRecord.objects.create(
        student_id="p15anon2", name="別人的資料", department="CSIE", grade=2,
    )

    content = _feasibility(client)

    assert 'data-identity-state="anonymous"' in content
    assert _LOGIN_COPY in content


def test_feasibility_non_student_account_gets_the_not_student_state(client) -> None:
    _major()
    user = User.objects.create_user(username="teacher2@example.edu", password="x")
    client.force_login(user)

    content = _feasibility(client)

    assert 'data-identity-state="not-student"' in content
    assert _NOT_STUDENT_COPY in content


# ---------------------------------------------------------------------------
# Mobile templates: dashboard_m / feasibility_m never carried the misleading
# copy, and must not grow it.
# ---------------------------------------------------------------------------


def test_mobile_dashboard_has_no_misleading_identity_copy(client) -> None:
    _major()
    _student_without_identity(client)

    content = _dashboard(client, HTTP_USER_AGENT=IPHONE_UA)

    assert _LOGIN_COPY not in content
    assert _NOT_STUDENT_COPY not in content
    assert "設定身分別" in content


def test_mobile_feasibility_has_no_misleading_identity_copy(client) -> None:
    _major()
    _student_without_identity(client)

    content = _feasibility(client, HTTP_USER_AGENT=IPHONE_UA)

    assert _LOGIN_COPY not in content
    assert _NOT_STUDENT_COPY not in content
