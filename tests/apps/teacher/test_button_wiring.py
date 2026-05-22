"""Regression tests for the UC-18 / UC-19 teacher button wiring.

Pin two fixes from ``fix/button-wiring``:

1. The "基本資訊 / 課綱 / 評分方式 / 學生名單 / 公告歷史" tabs on the
   edit-course page must declare ``type="button"``. Without that the
   tabs are implicit submit buttons inside a ``<form method="post">`` —
   so clicking 課綱 silently POSTs the half-filled form and the
   ``EditCourseView.post`` handler quietly overwrites the course with
   blank fields. This was a destructive UX trap.

2. ``templates/teacher/syllabus.html`` had two markup typos that
   produced invalid HTML — a missing ``<`` on ``</span>`` and a doubled
   ``<`` on ``<<button``. Confirm the rendered page does NOT contain
   those literal artefacts.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User

from apps.core.models import CourseRecord, TeacherRecord

pytestmark = pytest.mark.django_db


def _seed_teacher_with_login(client) -> tuple[TeacherRecord, CourseRecord]:
    teacher = TeacherRecord.objects.create(
        name="陳老師",
        email="chen@ntnu.edu.tw",
        department="CSIE",
        title="副教授",
    )
    course = CourseRecord.objects.create(
        code="CSIE4060",
        name="作業系統設計",
        credits=3,
        teacher=teacher,
        category="elective",
        timeslots=[{"day": 1, "period": 6}],
        capacity=40,
    )
    User.objects.create_user(username=teacher.email, password="demo1234")
    client.login(username=teacher.email, password="demo1234")
    return teacher, course


def test_edit_course_tabs_have_explicit_button_type(client) -> None:
    """Tabs inside the post form must be ``type="button"`` to avoid
    accidentally submitting the form when clicked. The 5 tab labels
    appear in this order, so check each one is paired with the
    explicit type declaration."""
    _, course = _seed_teacher_with_login(client)
    response = client.get(f"/teacher/courses/{course.code}/edit/")
    html = response.content.decode("utf-8")

    assert response.status_code == 200
    # Spot-check the dangerous ones — the non-active tabs that used to
    # silently submit the form when clicked.
    for label in ("課綱 / 進度", "評分方式", "學生名單", "公告歷史"):
        idx = html.find(label)
        assert idx != -1, f"Tab label {label!r} missing from rendered page"
        # The preceding ``<button`` opener must include ``type="button"``.
        # Search the nearest preceding tag (within 200 chars) — anything
        # smaller would be brittle to whitespace changes.
        prefix = html[max(0, idx - 200):idx]
        assert "type=\"button\"" in prefix, (
            f"Tab {label!r} is missing explicit type=\"button\" — clicking "
            "it would submit the form and wipe the course record."
        )


def test_syllabus_template_has_no_markup_typos(client) -> None:
    """Two markup typos from before the fix:
        - ``  /span>``    (missing ``<``)
        - ``<<button``    (doubled ``<``)
    were literal HTML in the rendered output. They've been corrected,
    so the rendered page should contain neither artefact."""
    _, course = _seed_teacher_with_login(client)
    response = client.get(f"/teacher/courses/{course.code}/syllabus/")
    html = response.content.decode("utf-8")

    assert response.status_code == 200
    # ``</span>`` should appear in valid form, never as ``/span>`` literal
    # at the start of a line.
    assert "\n  /span>" not in html
    assert "<<button" not in html


def test_edit_course_preview_link_points_to_review_detail(client) -> None:
    """The 預覽學生視角 link must open the student-facing reviews/<code>/
    page so the teacher can see exactly what students will see."""
    _, course = _seed_teacher_with_login(client)
    response = client.get(f"/teacher/courses/{course.code}/edit/")
    html = response.content.decode("utf-8")

    assert "預覽學生視角" in html
    assert f"/reviews/{course.code}/" in html


def test_dashboard_review_actions_are_passive(client) -> None:
    """The 有幫助 / 回應 / 檢舉 buttons inside each review on the teacher
    dashboard had no click handlers — clicking them silently did
    nothing. They've been replaced with a passive 有幫助 label that
    still surfaces the helpful count."""
    _seed_teacher_with_login(client)
    response = client.get("/teacher/")
    html = response.content.decode("utf-8")

    # The retired 回應 / 檢舉 affordances must not appear as <button>s.
    # Either they're absent, or they appear only as inline labels.
    # We assert the strongest signal: the literal "<button" + "回應" /
    # "<button" + "檢舉" pairing is gone.
    assert "回應</button>" not in html
    assert "檢舉</button>" not in html
