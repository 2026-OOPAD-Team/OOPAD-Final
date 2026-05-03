"""Tests for MobileAwareView — picks _m.html when request.is_mobile."""
from django.test import RequestFactory

from apps.core.views import MobileAwareView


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
