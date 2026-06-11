"""Tests for MeView — the /me/ personal hub page.

The mobile tabbar's 個人 tab points here. The page handles its own
anonymous state (login CTA card) instead of redirecting, and hides
student-only rows (修課紀錄) from teachers.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core.models import StudentRecord, TeacherRecord


def test_me_url_is_mounted_at_root() -> None:
    """core.urls is included at "" in config/urls.py, so the hub must
    resolve to exactly /me/ — the URL the tabbar links to."""
    assert reverse("core:me") == "/me/"


@pytest.mark.django_db
def test_anonymous_me_page_renders_login_cta() -> None:
    """Anonymous GET /me/ returns 200 with a login CTA — no redirect,
    no leaked personal rows."""
    client = Client()
    response = client.get(reverse("core:me"))
    assert response.status_code == 200
    body = response.content.decode("utf-8")
    assert "前往登入" in body
    assert "登入後可以管理通知、行事曆與主題設定。" in body
    # Student-only row must not render for guests.
    assert "修課紀錄" not in body


@pytest.mark.django_db
def test_authenticated_student_me_page_lists_personal_links() -> None:
    """A logged-in student sees every hub row plus the logout form."""
    User.objects.create_user(username="41143203s", password="x", first_name="黃以謙")
    StudentRecord.objects.create(
        student_id="41143203s", name="黃以謙", department="CSIE", grade=2,
    )

    client = Client()
    assert client.login(username="41143203s", password="x")
    response = client.get(reverse("core:me"))
    assert response.status_code == 200
    body = response.content.decode("utf-8")

    for label in ("通知中心", "行事曆同步", "主題設定", "修課紀錄", "登出"):
        assert label in body, f"Student hub should list {label}."
    # Header card: display name + student id.
    assert "黃以謙" in body
    assert "41143203s" in body
    # Logout is a POST form to the logout endpoint, not a GET link.
    assert reverse("core:logout") in body


@pytest.mark.django_db
def test_authenticated_teacher_me_page_hides_student_rows() -> None:
    """Teachers get the same hub minus the student-only 修課紀錄 row."""
    User.objects.create_user(
        username="lin@ntnu.edu.tw", password="x", first_name="林軒田", is_staff=True,
    )
    TeacherRecord.objects.create(
        name="林軒田", email="lin@ntnu.edu.tw", department="CSIE",
    )

    client = Client()
    assert client.login(username="lin@ntnu.edu.tw", password="x")
    response = client.get(reverse("core:me"))
    assert response.status_code == 200
    body = response.content.decode("utf-8")

    for label in ("通知中心", "行事曆同步", "主題設定", "登出"):
        assert label in body, f"Teacher hub should still list {label}."
    assert "修課紀錄" not in body, "Teacher hub must hide the student-only row."
