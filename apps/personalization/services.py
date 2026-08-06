"""ORM ↔ domain wiring for Group G views.

Two small jobs live here:

- ``current_theme(request)`` reads the user's selected theme name out
  of the session and looks it up in ``default_store()``. The base
  template's context processor uses this to apply CSS overrides
  site-wide.
- ``build_console_adapter`` / ``build_ics_adapter`` construct the
  UC-16 adapter the view needs, given the current student's
  enrollment and a target semester.
"""
from __future__ import annotations

from datetime import date

from apps.core import semester as current_semester
from apps.core.models import CourseRecord
from apps.core.services import course_records_to_domain
from domain.personalization.calendar_sync import (
    ConsoleCalendarSyncAdapter,
    IcsExportAdapter,
)
from domain.personalization.theme import (
    TimetableTheme,
    default_store,
)

_SESSION_KEY = "personalization.theme"


def current_theme(request) -> TimetableTheme:
    """Pick the theme to render the current request with.

    Order of preference:
      1. Session-stored ``personalization.theme`` (set by ThemeStoreView POST)
      2. Store default (first registered theme, i.e. LightTheme)
    """
    store = default_store()
    chosen = request.session.get(_SESSION_KEY) if hasattr(request, "session") else None
    if chosen:
        theme = store.find(chosen)
        if theme:
            return theme
    return store.default()


def set_theme(request, name: str) -> TimetableTheme | None:
    """Persist a theme choice in the session. Returns the theme or None."""
    theme = default_store().find(name)
    if theme is None:
        return None
    request.session[_SESSION_KEY] = theme.name
    return theme


def theme_context(request) -> dict:
    """Context processor: expose ``theme`` + ``theme_css_vars`` to templates.

    Registered in ``config/settings/base.py`` via TEMPLATES.OPTIONS so
    every render gets the current theme without each view having to
    remember to add it.
    """
    theme = current_theme(request)
    return {
        "theme": theme,
        "theme_css_vars": theme.css_variables(),
    }


def build_course_lookup() -> dict:
    """Hydrate every CourseRecord into a domain BaseCourse for adapter use.

    Returns a dict keyed by course code so adapter sync loops can look
    courses up without N+1 queries. The meeting times are the CURRENT
    term's (``apps.core.term_schedule``), which is the whole point for
    UC-16: the exported .ics anchors every event on this term's week-1
    Monday, so it must carry this term's weekdays and periods too.
    """
    return {
        course.code: course
        for course in course_records_to_domain(
            CourseRecord.objects.select_related("teacher").all(),
        )
    }


def build_console_adapter() -> ConsoleCalendarSyncAdapter:
    return ConsoleCalendarSyncAdapter(course_lookup=build_course_lookup())


def build_ics_adapter(
    *,
    semester_label: str = current_semester.CODE,
    semester_start_monday: date | None = None,
    week_count: int = 18,
) -> IcsExportAdapter:
    # Anchor calendar export at the active NTNU semester (sourced from
    # apps.core.semester) week-1 Monday by default. Override via kwarg
    # when re-using this builder for other semesters.
    #
    # The fallback used to be a hardcoded 114-1 anchor that no longer
    # matched anything and never moved at rollover (and was itself a week
    # late: 114-1 began 2025-09-01, not 2025-09-08).
    # It fired whenever the POSTed ``semester_start`` failed to parse, so
    # a malformed form value silently exported the current term's courses
    # onto dates from a different academic year. Both branches now read
    # the same constant every other page reads.
    return IcsExportAdapter(
        course_lookup=build_course_lookup(),
        semester_label=semester_label,
        semester_start_monday=(
            semester_start_monday
            or date.fromisoformat(current_semester.START_MONDAY)
        ),
        week_count=week_count,
    )
