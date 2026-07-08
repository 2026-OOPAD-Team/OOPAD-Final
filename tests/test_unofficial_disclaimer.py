"""B5: every page must carry a non-official-system disclaimer in the
footer so users understand this student project is not NTNU's official
course-selection system.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.django_db

_KEYWORD = "非國立臺灣師範大學官方系統"


def test_desktop_base_page_shows_disclaimer(client) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert _KEYWORD in response.content.decode("utf-8")


def test_mobile_base_page_shows_disclaimer(client) -> None:
    # A mobile user-agent routes MobileAwareView to the base_mobile chrome.
    mobile_ua = (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
    )
    response = client.get("/", HTTP_USER_AGENT=mobile_ua)
    assert response.status_code == 200
    assert _KEYWORD in response.content.decode("utf-8")
