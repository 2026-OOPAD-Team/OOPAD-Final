"""Group G views (placeholder)."""
from apps.core.views import MobileAwareView


class CalendarSyncView(MobileAwareView):
    template_name = "personalization/calendar.html"


class ThemeStoreView(MobileAwareView):
    template_name = "personalization/themes.html"
