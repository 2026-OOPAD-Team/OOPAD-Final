"""Group G views — UC-16 calendar sync + UC-17 theme store."""
from __future__ import annotations

from datetime import date

from django.http import HttpResponse, HttpResponseRedirect
from django.urls import reverse

from apps.core import semester as current_semester
from apps.core.models import StudentRecord
from apps.core.views import MobileAwareView
from apps.personalization.services import (
    build_console_adapter,
    build_ics_adapter,
    current_theme,
    set_theme,
)
from apps.planner.services import active_course_codes, active_enrollments
from domain.personalization.theme import default_store
from domain.planner.timetable_version import TimetableVersion


def _resolve_student(request) -> StudentRecord | None:
    """Return the logged-in user's StudentRecord, or None when anonymous.

    Anonymous / unsaved-student requests get None — the views render
    an empty-state page instead of crashing.
    """
    if not request.user.is_authenticated:
        return None
    try:
        return StudentRecord.objects.get(student_id=request.user.username)
    except StudentRecord.DoesNotExist:
        return None


def _student_version(student: StudentRecord | None) -> TimetableVersion | None:
    """Wrap the student's current-term schedule as a TimetableVersion.

    Sourced from ``apps.planner.services.active_course_codes`` — the same
    definition the planner grid and the home page read. The export anchors
    every event on THIS term's week-1 Monday
    (``CalendarSyncView.CURRENT_SEMESTER_START``), so a row from a term
    that already ended must never reach it: the previous unscoped query
    replayed two-year-old courses into the student's live calendar as
    18 weekly events each.
    """
    if student is None:
        return None
    return TimetableVersion(
        version_id=f"{student.student_id}-current",
        course_codes=tuple(active_course_codes(student)),
    )


def _course_rows(
    version: TimetableVersion | None,
    student: StudentRecord | None,
) -> list[dict[str, str | None]]:
    """Pair each exported course code with its display name.

    Names resolve through the student's own enrollment join — the
    version's codes come from that join in ``_student_version``, and
    ``CourseRecord.code`` is only unique per (school, code), so a bare
    ``code__in`` catalog lookup could surface a same-code course from
    another school. Codes without a match fall back to ``name=None``
    so the template renders the bare code instead of crashing.

    Scoped to the same current-term rows the codes came from, so a
    re-taken course shows the name of the section being taken now rather
    than whichever historical row the join happened to hit first.
    """
    if version is None or student is None:
        return []
    names = dict(
        active_enrollments(student)
        .filter(course__code__in=version.course_codes)
        .values_list("course__code", "course__name")
    )
    return [
        {"code": code, "name": names.get(code)}
        for code in version.course_codes
    ]


class CalendarSyncView(MobileAwareView):
    """UC-16 — show sync options for the current student's timetable.

    GET: render the page (no side effects).
    POST: dispatch on ``adapter`` form field:
        - ``console`` → run the console adapter, flash the resulting
          log lines back into the page.
        - ``ics``     → run the ICS adapter and stream the payload as
          a ``.ics`` download.
    """

    template_name = "personalization/calendar.html"

    # Alias the project-wide semester constants from ``apps.core.semester``.
    # Update there once per term rollover; this view picks the change up
    # without further edits.
    CURRENT_SEMESTER_LABEL = current_semester.CODE
    CURRENT_SEMESTER_START = current_semester.START_MONDAY

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        student = _resolve_student(self.request)
        version = _student_version(student)
        context["available"] = version is not None
        context["version"] = version
        context["course_count"] = len(version.course_codes) if version else 0
        context["course_rows"] = _course_rows(version, student)
        context["sync_result"] = self.request.session.pop(
            "personalization.calendar.last_result", None
        )
        # Expose so the template doesn't have to hardcode these values
        # inside the ICS download form.
        context["current_semester_label"] = self.CURRENT_SEMESTER_LABEL
        context["current_semester_start"] = self.CURRENT_SEMESTER_START
        return context

    def post(self, request, *args, **kwargs):
        version = _student_version(_resolve_student(request))
        if version is None:
            return HttpResponseRedirect(reverse("core:login"))

        adapter_name = request.POST.get("adapter", "console")

        if adapter_name == "ics":
            adapter = build_ics_adapter(
                semester_label=request.POST.get(
                    "semester", self.CURRENT_SEMESTER_LABEL,
                ),
                semester_start_monday=_parse_semester_start(
                    request.POST.get(
                        "semester_start", self.CURRENT_SEMESTER_START,
                    )
                ),
            )
            report = adapter.sync(version)
            response = HttpResponse(report.payload, content_type="text/calendar")
            filename = f"coursehub-{version.version_id}.ics"
            response["Content-Disposition"] = f'attachment; filename="{filename}"'
            return response

        # Default: console preview. The domain SyncReport.message is an
        # English developer string ("Logged N events for ..."); localize
        # here so the zh-TW UI never surfaces it.
        adapter = build_console_adapter()
        report = adapter.sync(version)
        request.session["personalization.calendar.last_result"] = {
            "message": (
                f"已產生 {report.event_count} 筆預覽事件（僅預覽，未對外發送）。"
            ),
            "event_count": report.event_count,
            "log": adapter.log,
        }
        return HttpResponseRedirect(reverse("personalization:calendar"))


def _parse_semester_start(raw: str) -> date | None:
    """Parse YYYY-MM-DD into a date; fall back to None on bad input."""
    try:
        return date.fromisoformat(raw)
    except (ValueError, TypeError):
        return None


class ThemeStoreView(MobileAwareView):
    """UC-17 — list available themes and persist the user's pick in session."""

    template_name = "personalization/themes.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        store = default_store()
        active = current_theme(self.request)
        context["themes"] = [
            {
                "name": t.name,
                "display_name": t.display_name,
                "description": t.description,
                "is_active": t.name == active.name,
                "css_vars": t.css_variables(),
            }
            for t in store.themes
        ]
        context["active_theme_name"] = active.name
        return context

    def post(self, request, *args, **kwargs):
        name = request.POST.get("theme", "").strip()
        set_theme(request, name)
        return HttpResponseRedirect(reverse("personalization:themes"))
