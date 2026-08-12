"""UC-16 / UC-17 view tests.

These exercise the wiring between the personalization domain
(Strategy + Adapter classes) and the Django view layer: theme
selection persists in session, ``.ics`` download returns calendar
content with the right MIME type, and the console adapter writes a
session entry the GET handler reads back.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from apps.core import semester as current_semester
from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授",
        email="lin@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )


@pytest.fixture
def student_user(teacher) -> tuple[StudentRecord, User]:
    """Build a logged-in student with one PLANNED + one ENROLLED course.

    Both rows sit in the CURRENT term: ``_student_version`` exports the
    student's active schedule, which is current-term only (see
    ``apps.planner.services.active_enrollments``). The fixture used to
    hardcode ``114-1``, which stopped being the current term long ago.
    """
    student = StudentRecord.objects.create(
        student_id="41143203s",
        name="黃以謙",
        department="CSIE",
        grade=2,
    )
    user = User.objects.create_user(username="41143203s", password="demo1234")
    course_a = CourseRecord.objects.create(
        code="CSIE2030",
        name="資料結構",
        credits=3,
        teacher=teacher,
        category="required",
        timeslots=[{"day": 1, "period": 3}, {"day": 3, "period": 5}],
    )
    course_b = CourseRecord.objects.create(
        code="GETW1101",
        name="藝術與生活",
        credits=2,
        teacher=teacher,
        category="ge",
        timeslots=[{"day": 5, "period": 11}],
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course_a,
        semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course_b,
        semester=current_semester.CODE,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )
    return student, user


# ---------------------------------------------------------------------------
# UC-17 ThemeStoreView
# ---------------------------------------------------------------------------


def test_theme_store_renders_full_catalog(client) -> None:
    response = client.get(reverse("personalization:themes"))
    assert response.status_code == 200
    themes = response.context["themes"]
    # Order matches ``default_store()``; eight registered strategies.
    assert [t["name"] for t in themes] == [
        "light", "dark", "classic",
        "sakura", "forest", "ocean",
        "twilight", "solarized-dark",
    ]


def test_theme_store_marks_light_active_by_default(client) -> None:
    response = client.get(reverse("personalization:themes"))
    assert response.context["active_theme_name"] == "light"


def test_post_theme_persists_in_session(client) -> None:
    response = client.post(
        reverse("personalization:themes"),
        {"theme": "dark"},
    )
    assert response.status_code == 302
    follow_up = client.get(reverse("personalization:themes"))
    assert follow_up.context["active_theme_name"] == "dark"


def test_post_unknown_theme_is_ignored(client) -> None:
    """A bogus theme name leaves the active theme unchanged."""
    client.post(reverse("personalization:themes"), {"theme": "dark"})
    client.post(reverse("personalization:themes"), {"theme": "not-a-theme"})
    follow_up = client.get(reverse("personalization:themes"))
    assert follow_up.context["active_theme_name"] == "dark"


def test_theme_css_vars_emitted_in_base_template(client) -> None:
    """When the user picks the dark theme, the base template renders
    its CSS variable overrides inside a ``<style id=\"theme-overrides\">``
    block so the whole site reflects the choice."""
    client.post(reverse("personalization:themes"), {"theme": "dark"})
    response = client.get(reverse("personalization:themes"))
    html = response.content.decode()
    assert 'id="theme-overrides"' in html
    assert "--bg" in html
    assert "#0f172a" in html
    # data-theme attribute on <html> also flips.
    assert 'data-theme="dark"' in html


# ---------------------------------------------------------------------------
# UC-16 CalendarSyncView
# ---------------------------------------------------------------------------


def test_calendar_view_anonymous_shows_login_prompt(client) -> None:
    response = client.get(reverse("personalization:calendar"))
    assert response.status_code == 200
    assert response.context["available"] is False


def test_calendar_view_authenticated_lists_courses(client, student_user) -> None:
    _, user = student_user
    client.force_login(user)
    response = client.get(reverse("personalization:calendar"))
    assert response.status_code == 200
    assert response.context["available"] is True
    assert response.context["course_count"] == 2
    codes = list(response.context["version"].course_codes)
    assert "CSIE2030" in codes
    assert "GETW1101" in codes


def test_calendar_view_shows_course_names_next_to_codes(client, student_user) -> None:
    """The export list pairs each code with its course name, so the
    page renders human-readable rows instead of bare codes. The name
    lookup is scoped to the student's own enrollments: ``code`` is only
    unique per (school, code), so a same-code course from another
    school must not shadow the student's course name."""
    _, user = student_user
    # Same code, different school, different name — legal under the
    # (school, code) unique constraint and must never win the lookup.
    CourseRecord.objects.create(
        code="CSIE2030",
        school="other-u",
        name="他校同代碼課程",
        credits=3,
        category="required",
        timeslots=[],
    )
    client.force_login(user)
    response = client.get(reverse("personalization:calendar"))
    assert response.status_code == 200
    rows = response.context["course_rows"]
    assert {"code": "CSIE2030", "name": "資料結構"} in rows
    assert {"code": "GETW1101", "name": "藝術與生活"} in rows
    html = response.content.decode()
    assert "資料結構" in html
    assert "藝術與生活" in html
    assert "他校同代碼課程" not in html


def test_calendar_post_console_stashes_log_in_session(client, student_user) -> None:
    _, user = student_user
    client.force_login(user)
    redirect = client.post(
        reverse("personalization:calendar"),
        {"adapter": "console"},
    )
    assert redirect.status_code == 302
    follow_up = client.get(reverse("personalization:calendar"))
    result = follow_up.context["sync_result"]
    assert result is not None
    assert result["event_count"] == 3  # 2 slots for 資料結構 + 1 for 藝術與生活
    # User-facing copy is localized in the view — the domain layer's
    # English "Logged N events..." string must not leak to the page.
    assert "已產生 3 筆預覽事件" in result["message"]


def test_calendar_post_ics_returns_calendar_attachment(client, student_user) -> None:
    _, user = student_user
    client.force_login(user)
    response = client.post(
        reverse("personalization:calendar"),
        {"adapter": "ics", "semester": "114-1", "semester_start": "2025-09-01"},
    )
    assert response.status_code == 200
    assert response["Content-Type"] == "text/calendar"
    assert response["Content-Disposition"].startswith("attachment; filename=")
    body = response.content.decode()
    assert body.startswith("BEGIN:VCALENDAR")
    assert "BEGIN:VEVENT" in body
    assert "資料結構" in body


def test_calendar_post_when_anonymous_redirects_to_login(client) -> None:
    response = client.post(
        reverse("personalization:calendar"),
        {"adapter": "console"},
    )
    assert response.status_code == 302
    assert reverse("core:login") in response["Location"]
