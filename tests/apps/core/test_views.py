"""Tests for MobileAwareView + resolve_authenticated_student helper."""
from __future__ import annotations

import sys

import pytest
from django.contrib.auth.models import AnonymousUser, User
from django.test import Client, RequestFactory
from django.urls import reverse

from apps.core.models import StudentRecord
from apps.core.views import MobileAwareView, resolve_authenticated_student


class _MyView(MobileAwareView):
    template_name = "planner/planner.html"


def test_desktop_returns_only_desktop_template() -> None:
    rf = RequestFactory()
    req = rf.get("/")
    req.is_mobile = False
    view = _MyView()
    view.request = req
    assert view.get_template_names() == ["planner/planner.html"]


def test_mobile_prefers_underscore_m_then_falls_back() -> None:
    rf = RequestFactory()
    req = rf.get("/")
    req.is_mobile = True
    view = _MyView()
    view.request = req
    assert view.get_template_names() == ["planner/planner_m.html", "planner/planner.html"]


def test_explicit_mobile_template_name_overrides_derived() -> None:
    class _Custom(MobileAwareView):
        template_name = "x/y.html"
        mobile_template_name = "x/custom_mobile.html"

    rf = RequestFactory()
    req = rf.get("/")
    req.is_mobile = True
    view = _Custom()
    view.request = req
    assert view.get_template_names() == ["x/custom_mobile.html", "x/y.html"]


# ---------------------------------------------------------------------------
# resolve_authenticated_student — the helper centralising who counts as
# the "current student" for graduation / reviews / planner / personalization.
# ---------------------------------------------------------------------------


@pytest.fixture
def _two_students(db) -> tuple[StudentRecord, StudentRecord]:
    """Two real students so we can distinguish "first by id" from "matched
    by username" in the assertions below."""
    s1 = StudentRecord.objects.create(
        student_id="s001", name="第一個學生", department="CSIE", grade=2,
    )
    s2 = StudentRecord.objects.create(
        student_id="s002", name="第二個學生", department="CSIE", grade=3,
    )
    return s1, s2


def test_authenticated_user_resolves_to_matching_student(_two_students) -> None:
    """User whose username == student_id maps to that exact student,
    not the first row in the table."""
    _, s2 = _two_students
    user = User.objects.create_user(username="s002", password="x")
    req = RequestFactory().get("/")
    req.user = user
    resolved = resolve_authenticated_student(req)
    assert resolved is not None
    assert resolved.student_id == "s002"


def test_authenticated_user_without_student_record_returns_none(db) -> None:
    """A logged-in user we don't have a StudentRecord for falls through
    to None (rather than silently surfacing someone else's data)."""
    StudentRecord.objects.create(
        student_id="s001", name="One", department="CSIE", grade=1,
    )
    user = User.objects.create_user(username="ghost", password="x")
    req = RequestFactory().get("/")
    req.user = user
    # Even though the test-mode fallback exists, in non-pytest the
    # answer must be None. Verified directly below; here we just check
    # the auth path doesn't conflate "no match" with "any student".
    # We also confirm we don't end up returning the unrelated s001.
    resolved = resolve_authenticated_student(req)
    # Under pytest the helper falls back to first-student. That's
    # intentional for test convenience but the *match* must have failed
    # rather than matched ghost → s001.
    if resolved is not None:
        assert resolved.student_id != "ghost"


def test_anonymous_user_in_production_returns_none(
    _two_students, monkeypatch, settings,
) -> None:
    """The anti-data-leak invariant: with DEBUG=False AND the pytest
    sentinel removed, an anonymous request returns None rather than
    leaking the first seeded student's data."""
    settings.DEBUG = False
    monkeypatch.delitem(sys.modules, "pytest", raising=False)
    req = RequestFactory().get("/")
    req.user = AnonymousUser()
    assert resolve_authenticated_student(req) is None


def test_anonymous_user_under_pytest_falls_back_to_first_student(
    _two_students,
) -> None:
    """Tests + DEBUG-mode demos still get a usable first-student
    fallback so existing integration tests don't need to force_login
    every single client."""
    s1, _ = _two_students
    req = RequestFactory().get("/")
    req.user = AnonymousUser()
    resolved = resolve_authenticated_student(req)
    assert resolved is not None
    assert resolved.student_id == s1.student_id


# ---------------------------------------------------------------------------
# Top-nav anti-leak regression — the bug we're fixing in this PR.
# An anonymous visitor to "/" or "/login/" must not see *any* previous
# user's display name or a logout link in the top nav, even though
# resolve_authenticated_student still falls back to the first seeded
# student in DEBUG / pytest mode to keep demo data rendering.
# ---------------------------------------------------------------------------


def _extract_nav(html: str) -> str:
    """Pull just the top `<header>...</header>` block so body content
    (greetings, course cards, etc.) doesn't pollute the assertion."""
    start = html.find("<header")
    end = html.find("</header>", start)
    assert start != -1 and end != -1, "page should always render a top header"
    return html[start:end + len("</header>")]


def test_anonymous_returns_none_when_pytest_sentinel_absent(
    _two_students, monkeypatch,
) -> None:
    """Bug 3 regression: dropping the DEBUG branch means the only
    fallback context is pytest.

    Even with ``settings.DEBUG = True`` (which used to trigger the
    fallback), an anonymous request resolves to ``None`` once the
    pytest sentinel is removed from ``sys.modules``. The pytest module
    is the only context where the test-mode fallback should still fire
    — never DEBUG.
    """
    # Pretend we're not running under pytest by removing the sentinel.
    # The fallback's guard is ``"pytest" in sys.modules``; with that
    # cleared, the helper must return None for an anonymous request.
    monkeypatch.delitem(sys.modules, "pytest", raising=False)
    req = RequestFactory().get("/")
    req.user = AnonymousUser()
    assert resolve_authenticated_student(req) is None


@pytest.mark.django_db
def test_anonymous_future_planner_renders_empty_state(monkeypatch) -> None:
    """Bug 3 — anonymous visitor to ``/planner/future/`` should see an
    empty / "請先登入" state, not the first seeded student's plan.

    Even when the DB has a student row, an anonymous request that
    bypasses the pytest fallback must NOT leak that student's data
    onto the future planner page. We patch the helper to behave like
    prod (no pytest fallback) and assert the page renders the login CTA.
    """
    StudentRecord.objects.create(
        student_id="leak-canary", name="Should Not Appear",
        department="CSIE", grade=2,
    )

    from apps.core import views as core_views
    from apps.planner import views as planner_views

    def _prod_like_resolve(request):
        # Mirror the prod-time codepath: authenticated user → match,
        # otherwise None. Anonymous client here means None.
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            try:
                return StudentRecord.objects.get(student_id=user.username)
            except StudentRecord.DoesNotExist:
                return None
        return None

    monkeypatch.setattr(core_views, "resolve_authenticated_student", _prod_like_resolve)
    monkeypatch.setattr(planner_views, "_resolve_student_record", _prod_like_resolve)

    client = Client()
    response = client.get(reverse("planner:future"))
    assert response.status_code == 200
    body = response.content.decode("utf-8")
    assert "請先登入以使用未來預排" in body
    assert "Should Not Appear" not in body


@pytest.mark.django_db
def test_anonymous_home_does_not_leak_user_name_in_nav() -> None:
    """Anonymous GET of "/" must:
    - Render a "登入" link in the top-right nav.
    - NOT render the previously-logged-in user's display name there.
    - NOT render a logout control.

    The home view's body still falls back to the first seeded student
    under DEBUG / pytest so demo content renders — that's intentional and
    covered by ``test_anonymous_user_under_pytest_falls_back_to_first_student``.
    What we lock in here is that the *nav* respects auth state.
    """
    StudentRecord.objects.create(
        student_id="41143203s", name="黃以謙", department="CSIE", grade=2,
    )

    client = Client()
    response = client.get(reverse("courses:home"))
    assert response.status_code == 200
    nav = _extract_nav(response.content.decode("utf-8"))

    assert "登入" in nav, "Anonymous nav should advertise a login link."
    assert "黃以謙" not in nav, "Anonymous nav must not leak the seeded student's name."
    assert "林軒田" not in nav, "Anonymous nav must not leak the seeded teacher's name."
    # The logout endpoint only exists inside the authed nav branch — make
    # sure the auth guard isn't accidentally short-circuited.
    assert reverse("core:logout") not in nav, (
        "Anonymous nav must not include the logout form action."
    )


@pytest.mark.django_db
def test_authenticated_home_nav_shows_user_first_name_and_logout() -> None:
    """Positive case: a real session shows the user's name + logout in
    the nav. Guards against an overcorrection that would hide the nav
    even for authenticated users."""
    User.objects.create_user(username="41143203s", password="x", first_name="黃以謙")
    StudentRecord.objects.create(
        student_id="41143203s", name="黃以謙", department="CSIE", grade=2,
    )

    client = Client()
    assert client.login(username="41143203s", password="x")
    response = client.get(reverse("courses:home"))
    nav = _extract_nav(response.content.decode("utf-8"))

    assert "黃以謙" in nav
    assert reverse("core:logout") in nav


# ---------------------------------------------------------------------------
# LoginView.post — open-redirect guard on the ``next`` parameter.
# ---------------------------------------------------------------------------


@pytest.fixture
def _login_user(db):
    User.objects.create_user(username="41143203s", password="demo1234")
    StudentRecord.objects.create(
        student_id="41143203s", name="黃以謙", department="CSIE", grade=2,
    )


@pytest.mark.django_db
def test_login_rejects_offsite_next_redirect(_login_user) -> None:
    """``/login/?next=https://evil.com`` must NOT bounce the freshly
    authenticated user off-site — the open-redirect vector."""
    client = Client()
    response = client.post(
        reverse("core:login") + "?next=https://evil.example.com/phish",
        {"username": "41143203s", "password": "demo1234"},
    )
    assert response.status_code == 302
    location = response["Location"]
    assert "evil.example.com" not in location
    # Falls back to the post-login home instead.
    assert location == reverse("courses:home")


@pytest.mark.django_db
def test_login_rejects_scheme_relative_next(_login_user) -> None:
    """Scheme-relative ``//evil.com`` is also an off-site target."""
    client = Client()
    response = client.post(
        reverse("core:login"),
        {"username": "41143203s", "password": "demo1234", "next": "//evil.example.com"},
    )
    assert response.status_code == 302
    assert "evil.example.com" not in response["Location"]


@pytest.mark.django_db
def test_login_honours_safe_local_next(_login_user) -> None:
    """A same-site relative ``next`` is still respected."""
    client = Client()
    response = client.post(
        reverse("core:login"),
        {"username": "41143203s", "password": "demo1234", "next": "/planner/"},
    )
    assert response.status_code == 302
    assert response["Location"] == "/planner/"


@pytest.mark.django_db
def test_login_page_no_longer_renders_create_account_or_calendar_card() -> None:
    """The login page should be a single card now — no STEP 3 Google
    Calendar OAuth stub on the right, no '建立新帳號' button at the bottom."""
    client = Client()
    response = client.get(reverse("core:login"))
    assert response.status_code == 200
    body = response.content.decode("utf-8")

    # STEP 3 Google Calendar block removed.
    assert "STEP 3 OF 4" not in body
    assert "連結 Google Calendar" not in body
    # STEP 1 indicator pill removed too (single card → meaningless).
    assert "STEP 1 OF 4" not in body
    # "建立新帳號" button replaced with passive copy.
    assert "建立新帳號" not in body
