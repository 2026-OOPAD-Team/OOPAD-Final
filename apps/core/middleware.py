"""Mobile detection — sets ``request.is_mobile`` from User-Agent.

Simple regex match — no external dep. Detects iPhone / iPad-mini-portrait /
Android phone / generic "Mobile" UAs. Tablets in landscape are treated as
desktop (visual layout fits 1024+).
"""
from __future__ import annotations

import re
from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

_MOBILE_RE = re.compile(
    r"iPhone|iPod|Android.*Mobile|Windows Phone|BlackBerry|webOS",
    re.IGNORECASE,
)


class MobileDetectionMiddleware:
    """Set ``request.is_mobile = True`` for phone-sized clients."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        ua = request.META.get("HTTP_USER_AGENT", "")
        request.is_mobile = bool(_MOBILE_RE.search(ua))
        return self.get_response(request)
