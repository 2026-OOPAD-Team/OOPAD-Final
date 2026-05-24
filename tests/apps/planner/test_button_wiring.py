"""Regression tests for the UC-5 / UC-9 planner button wiring.

Pin two fixes from ``fix/button-wiring``:

1. The Undo / Redo / 儲存方案 / 清除 controls on the planner EditView used
   to render as clickable ``<button>`` elements with no handlers. They've
   been retired to disabled-or-passive treatment so the page no longer
   ships affordances that silently do nothing.

2. ``templates/planner/future_planner.html`` had three header buttons
   (匯入歷年成績 / 檢查先修 / 儲存預排) with no handlers. The two genuinely
   unsupported ones are now passive labels; "檢查先修" was rewired to
   the existing graduation dashboard which DOES show prereq status.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User

from apps.core.models import StudentRecord

pytestmark = pytest.mark.django_db


def _seed_student_session(client) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="s002",
        name="王大同",
        department="CSIE",
        grade=2,
    )
    User.objects.create_user(username=student.student_id, password="demo1234")
    client.login(username=student.student_id, password="demo1234")
    return student


def test_edit_view_undo_redo_buttons_are_disabled(client) -> None:
    """UC-5 in-browser undo/redo isn't wired to a backing endpoint, so
    the buttons should render as ``disabled`` rather than clickable
    no-ops."""
    _seed_student_session(client)
    response = client.get("/planner/current/edit/")
    html = response.content.decode("utf-8")

    assert response.status_code == 200
    # Disabled attribute should sit on the undo / redo buttons.
    assert "id=\"undo-btn\"" in html
    assert "id=\"redo-btn\"" in html
    # Each button must declare ``disabled`` so the browser greys it out
    # and ignores click events. The exact attribute placement varies,
    # so check the disabled token is in the same chunk of HTML as each
    # button id.
    undo_idx = html.find("id=\"undo-btn\"")
    undo_chunk = html[max(0, undo_idx - 200):undo_idx + 200]
    assert "disabled" in undo_chunk

    redo_idx = html.find("id=\"redo-btn\"")
    redo_chunk = html[max(0, redo_idx - 200):redo_idx + 200]
    assert "disabled" in redo_chunk


def test_future_planner_check_prereq_button_wired_client_side(
    client,
) -> None:
    """檢查先修 now runs a client-side dependency walk over the saved
    plan (see ``static/js/future-planner.js`` :: ``window.checkPrereqs``).
    The header button hands off to it via an onclick handler."""
    _seed_student_session(client)
    response = client.get("/planner/future/")
    html = response.content.decode("utf-8")

    assert response.status_code == 200
    assert "檢查先修" in html
    assert "window.checkPrereqs" in html


def test_future_planner_save_button_wired_to_endpoint(client) -> None:
    """儲存預排 is now a live button — clicking it force-flushes the
    debounced save handler exposed by future-planner.js. The 匯入歷年
    成績 chip stays passive (out of UC-9 scope)."""
    _seed_student_session(client)
    response = client.get("/planner/future/")
    html = response.content.decode("utf-8")

    assert "匯入歷年成績" in html
    assert "儲存預排" in html
    # The save chip is now an active <button> wired to savePlanNow.
    assert "window.savePlanNow" in html
    # 匯入歷年成績 stays passive.
    assert "匯入歷年成績（尚未開放）" in html
    # Endpoint URL is reachable from the template payload.
    assert "/planner/future/save/" in html
