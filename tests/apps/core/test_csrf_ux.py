"""CSRF failure UX — friendly page + submit-time token resync.

Django rotates the CSRF token on login, so a form rendered before an
account switch in another tab 403s on submit. Two layers ship here:
base.html re-reads the cookie into csrfmiddlewaretoken at submit time,
and any remaining failure renders a zh-TW explanation instead of the
bare 「禁止 (403)」.
"""
from __future__ import annotations

import pytest
from django.test import Client

pytestmark = pytest.mark.django_db


def test_csrf_failure_renders_friendly_page() -> None:
    client = Client(enforce_csrf_checks=True)
    response = client.post("/login/", {"username": "x", "password": "y"})
    assert response.status_code == 403
    content = response.content.decode()
    assert "這個頁面已經過期" in content
    assert "另一個分頁登入或登出" in content
    # The default debug hint must be gone.
    assert "DEBUG=True" not in content


def test_base_template_resyncs_token_at_submit_time() -> None:
    content = Client().get("/login/").content.decode()
    # The capture-phase submit handler that refreshes
    # csrfmiddlewaretoken from the live cookie.
    assert "csrfmiddlewaretoken" in content
    assert "document.addEventListener('submit'" in content
    assert "csrftoken=([^;]*)" in content
