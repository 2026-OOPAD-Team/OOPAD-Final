"""The teacher role must not be wired to Django's ``is_staff`` flag.

``seed_data`` used to set ``is_staff=True`` on every seeded teacher so
that ``_post_login_redirect`` / the ``is_teacher`` context processor
could recognise faculty. Because the demo teacher credential is printed
on the public login page and ``railway.json`` re-seeds on every deploy,
that turned a publicly advertised password into a Django Admin session:
the account was an empty shell only for as long as nobody registered a
ModelAdmin the teacher could see or granted the account a permission.

The teacher portal already authorises on ``TeacherRecord`` alone
(``apps.teacher.views.TeacherOnlyMixin``), so the role flag is
redundant. These tests pin that:

  - seeded teachers carry no ``is_staff`` / ``is_superuser`` bit and get
    bounced off ``/admin/``,
  - seeded teachers keep full teacher-portal access,
  - every remaining reader of the role (post-login redirect, ``is_teacher``
    template flag) works for a teacher whose ``is_staff`` is False.
"""
from __future__ import annotations

import io

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.core.management.commands.seed_data import _DEMO_PASSWORD
from apps.core.models import TeacherRecord

pytestmark = pytest.mark.django_db

# The teacher credential printed on templates/core/login.html.
_DEMO_TEACHER = "lin@ntnu.edu.tw"


def _run_seed() -> None:
    call_command("seed_data", stdout=io.StringIO(), stderr=io.StringIO())


def _demo_teacher_client() -> Client:
    client = Client()
    assert client.login(username=_DEMO_TEACHER, password=_DEMO_PASSWORD)
    return client


def test_seeded_teachers_carry_no_admin_flags() -> None:
    """No seeded teacher may hold the staff/superuser bits."""
    _run_seed()
    teacher_emails = set(TeacherRecord.objects.values_list("email", flat=True))
    assert _DEMO_TEACHER in teacher_emails
    for user in User.objects.filter(username__in=teacher_emails):
        assert not user.is_staff, f"{user.username} must not be Django staff"
        assert not user.is_superuser, f"{user.username} must not be superuser"


def test_seeded_teacher_is_bounced_off_django_admin() -> None:
    """The publicly advertised demo teacher must not open an admin session."""
    _run_seed()
    response = _demo_teacher_client().get(reverse("admin:index"))
    assert response.status_code == 302
    assert response.headers["Location"].startswith(reverse("admin:login"))


def test_seeded_teacher_keeps_teacher_portal_access() -> None:
    """Dropping the staff bit must not cost the teacher their own portal."""
    _run_seed()
    response = _demo_teacher_client().get(reverse("teacher:dashboard"))
    assert response.status_code == 200


def test_reseed_demotes_a_preexisting_staff_teacher() -> None:
    """A site seeded before this fix must lose the staff bit on re-deploy."""
    legacy = User.objects.create_user(
        username=_DEMO_TEACHER, email=_DEMO_TEACHER, password=_DEMO_PASSWORD,
        is_staff=True,
    )
    _run_seed()
    legacy.refresh_from_db()
    assert not legacy.is_staff


def test_login_redirects_a_non_staff_teacher_to_the_dashboard() -> None:
    """The post-login hop must key off TeacherRecord, not ``is_staff``."""
    User.objects.create_user(
        username=_DEMO_TEACHER, password="x", first_name="林軒田", is_staff=False,
    )
    TeacherRecord.objects.create(
        name="林軒田", email=_DEMO_TEACHER, department="CSIE",
    )

    response = Client().post(
        reverse("core:login"), {"username": _DEMO_TEACHER, "password": "x"},
    )

    assert response.status_code == 302
    assert response.headers["Location"] == reverse("teacher:dashboard")


def test_is_teacher_flag_holds_for_a_non_staff_teacher() -> None:
    """The nav/hub ``is_teacher`` flag must key off TeacherRecord too."""
    User.objects.create_user(
        username=_DEMO_TEACHER, password="x", first_name="林軒田", is_staff=False,
    )
    TeacherRecord.objects.create(
        name="林軒田", email=_DEMO_TEACHER, department="CSIE",
    )

    client = Client()
    assert client.login(username=_DEMO_TEACHER, password="x")
    body = client.get(reverse("core:me")).content.decode("utf-8")

    assert "修課紀錄" not in body, "Teacher hub must hide the student-only row."
