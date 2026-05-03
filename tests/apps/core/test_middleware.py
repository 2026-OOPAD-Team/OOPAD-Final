"""Tests for MobileDetectionMiddleware — sets request.is_mobile from User-Agent."""

from django.test import RequestFactory

from apps.core.middleware import MobileDetectionMiddleware


def _process(ua: str) -> bool:
    rf = RequestFactory()
    request = rf.get("/", HTTP_USER_AGENT=ua)
    mw = MobileDetectionMiddleware(get_response=lambda r: None)
    mw(request)
    return request.is_mobile


def test_iphone_is_mobile() -> None:
    assert _process(
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
    ) is True


def test_android_is_mobile() -> None:
    assert _process(
        "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
    ) is True


def test_desktop_chrome_not_mobile() -> None:
    assert _process(
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ) is False


def test_empty_ua_not_mobile() -> None:
    assert _process("") is False
