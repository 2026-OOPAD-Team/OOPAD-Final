"""Group A views — UC-1, UC-2.

Owner: 呂益鈞
Stub views — to be filled.
"""
from apps.core.views import MobileAwareView


class HomeView(MobileAwareView):
    """P0 home / dashboard."""

    template_name = "courses/home.html"


class SearchView(MobileAwareView):
    """UC-1: course search with TimeSlot Grid + filters."""

    template_name = "courses/search.html"


class NLSearchView(MobileAwareView):
    """UC-2: natural-language search."""

    template_name = "courses/search_nl.html"
