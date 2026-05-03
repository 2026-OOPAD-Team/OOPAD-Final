"""Shared view base classes."""
from __future__ import annotations

from django.views.generic import TemplateView


class MobileAwareView(TemplateView):
    """TemplateView that picks ``<name>_m.html`` when ``request.is_mobile``.

    Subclass sets ``template_name`` (desktop). Mobile name is derived by
    inserting ``_m`` before the ``.html`` extension, or set explicitly via
    ``mobile_template_name``.

    When mobile is requested, returns both names so Django falls back to the
    desktop template if the mobile one doesn't exist.
    """

    mobile_template_name: str | None = None

    def get_template_names(self) -> list[str]:
        if not getattr(self.request, "is_mobile", False):
            return [self.template_name]
        mobile = self.mobile_template_name or self._derive_mobile_name(self.template_name)
        return [mobile, self.template_name]

    @staticmethod
    def _derive_mobile_name(name: str) -> str:
        if name.endswith(".html"):
            return name[:-5] + "_m.html"
        return name + "_m"


class LoginView(MobileAwareView):
    """X1: Login / register page (independent auth — no SSO)."""
    template_name = "core/login.html"


class OnboardingView(MobileAwareView):
    """X2: 4-step first-time onboarding (dept / grade / imported credits / graduation goal)."""
    template_name = "core/onboarding.html"


class NotificationsView(MobileAwareView):
    """X4: Notifications center (course updates, reviews, system grouping)."""
    template_name = "core/notifications.html"
