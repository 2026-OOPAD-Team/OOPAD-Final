"""UC-16 — Google Calendar (or any calendar) sync, via Adapter pattern.

The ``CalendarSyncAdapter`` ABC keeps the planner ignorant of how a
``TimetableVersion`` actually reaches a calendar — concrete adapters
plug in different transports.

Two adapters ship with this module:

- ``ConsoleCalendarSyncAdapter``: writes a human-readable description
  of every scheduled event to a logger. Useful for tests / a fallback
  "preview" before pulling the trigger on a real sync.
- ``IcsExportAdapter``: emits an RFC-5545 ``.ics`` payload that any
  calendar app (Google Calendar, Apple Calendar, Outlook) can import.
  No OAuth needed — the user just downloads the file and double-clicks
  it. This is the most practical "calendar sync" for a school demo.

A real ``GoogleCalendarSyncAdapter`` (OAuth + Google Calendar API)
would slot in here too — it just isn't worth the Google Cloud Console
setup for the project demo. The Adapter pattern keeps that door open.
"""
from __future__ import annotations

import logging
import uuid
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.planner.timetable_version import TimetableVersion

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SyncReport:
    """Outcome of a single ``CalendarSyncAdapter.sync`` call.

    Attributes:
        adapter_name: identifier of the adapter that produced this
            report — handy for logging which transport ran.
        success: True if the calendar accepted the version.
        message: human-readable status for the UI.
        event_count: how many calendar events were emitted.
        payload: optional textual payload (e.g. ``.ics`` content) the
            UI can offer as a download. Empty for transports that
            push directly to a remote calendar.
    """

    adapter_name: str
    success: bool
    message: str
    event_count: int = 0
    payload: str = ""


class CalendarSyncAdapter(ABC):
    """Adapt a calendar service to the planner's TimetableVersion.

    Subclasses must implement ``sync()`` and return a ``SyncReport``.
    The previous abstract returned ``None``; the new contract keeps
    callers honest about whether the sync actually worked.
    """

    name: str = "abstract"

    @abstractmethod
    def sync(self, version: TimetableVersion) -> SyncReport:
        """Push or update the given version to the underlying calendar."""


# ---------------------------------------------------------------------------
# Period-time map
# ---------------------------------------------------------------------------
# NTNU 校本部 fallback schedule. Period integers match the values stored
# in ``BaseCourse.timeslots`` for NTNU rows (1..15 where 11..15 = A..E).
# Adapters now accept a ``period_windows`` parameter so callers can
# inject another school's mapping (resolved from ``SchoolPeriodSchedule``)
# without touching this module — keeping the domain layer Django-free
# while still supporting multi-school deployments.
#
# When an adapter is constructed without an explicit ``period_windows``,
# ``NTNU_MAIN_PERIODS`` below is used. This preserves the historical
# single-school behavior for any callsite that hasn't been updated yet.

NTNU_MAIN_PERIODS: Mapping[int, tuple[time, time]] = {
    1:  (time(8, 10),  time(9, 0)),
    2:  (time(9, 10),  time(10, 0)),
    3:  (time(10, 20), time(11, 10)),
    4:  (time(11, 20), time(12, 10)),
    5:  (time(12, 20), time(13, 10)),
    6:  (time(13, 20), time(14, 10)),
    7:  (time(14, 20), time(15, 10)),
    8:  (time(15, 30), time(16, 20)),
    9:  (time(16, 30), time(17, 20)),
    10: (time(17, 30), time(18, 20)),
    11: (time(18, 40), time(19, 30)),   # A
    12: (time(19, 35), time(20, 25)),   # B
    13: (time(20, 30), time(21, 20)),   # C
    14: (time(21, 25), time(22, 15)),   # D
}


def _resolve_window(
    slot,
    period_windows: Mapping[int, tuple[time, time]],
) -> tuple[time, time] | None:
    """Pick the most reliable wall-clock pair for ``slot``.

    Prefers the slot's own ``start_time`` / ``end_time`` when present
    (e.g. populated by ``import_data`` from ``SchoolPeriodSchedule``).
    Falls back to the adapter's injected ``period_windows`` map keyed
    by period integer so legacy callers still work.
    """
    if getattr(slot, "has_wall_clock", False):
        return slot.start_time, slot.end_time
    return period_windows.get(slot.period)


# ---------------------------------------------------------------------------
# Concrete adapters
# ---------------------------------------------------------------------------


@dataclass
class ConsoleCalendarSyncAdapter(CalendarSyncAdapter):
    """Log each event the sync would create. No external side effects.

    Useful for unit tests and as a "dry run" preview before invoking a
    real adapter.

    ``period_windows`` defaults to NTNU 校本部 to keep legacy callers
    working; pass a different map (e.g. resolved from
    ``apps.core.services.school_period_map``) for other schools.
    """

    course_lookup: Mapping[str, BaseCourse]
    log: list[str] = field(default_factory=list)
    name: str = "console"
    period_windows: Mapping[int, tuple[time, time]] = field(
        default_factory=lambda: dict(NTNU_MAIN_PERIODS),
    )

    def sync(self, version: TimetableVersion) -> SyncReport:
        events: list[str] = []
        day_labels = {
            1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "日",
        }
        for code in version.course_codes:
            course = self.course_lookup.get(code)
            if course is None:
                logger.warning("Console adapter: unknown course code %s", code)
                continue
            for slot in course.timeslots:
                window = _resolve_window(slot, self.period_windows)
                clock = (
                    f"{window[0]:%H:%M}–{window[1]:%H:%M}"
                    if window else f"period {slot.period}"
                )
                line = (
                    f"[{version.version_id}] 週{day_labels.get(slot.day, slot.day)}"
                    f" {clock} · {course.code} {course.name}"
                )
                events.append(line)
                logger.info(line)
        self.log.extend(events)
        return SyncReport(
            adapter_name=self.name,
            success=True,
            message=f"Logged {len(events)} events for {version.version_id}.",
            event_count=len(events),
        )


@dataclass
class IcsExportAdapter(CalendarSyncAdapter):
    """Render the version as an RFC-5545 ``.ics`` file.

    Each course timeslot becomes a recurring weekly event. The semester
    is anchored at ``semester_start_monday`` (a date object pointing at
    week-1 Monday) and the recurrence ends after ``week_count`` weeks.

    The returned ``SyncReport.payload`` is the ``.ics`` text; the
    Django view writes it to an HTTP response with the right MIME type.
    """

    course_lookup: Mapping[str, BaseCourse]
    semester_label: str
    semester_start_monday: date
    week_count: int = 18
    tz_name: str = "Asia/Taipei"
    prodid: str = "-//NTNU CourseHub//UC-16//ZH-TW"
    name: str = "ics"
    # Injectable period window map so the same adapter class can emit
    # ICS for any school. Defaults to NTNU 校本部 — pass a different
    # mapping (built from ``apps.core.services.school_period_map``) when
    # the version belongs to another school or campus.
    period_windows: Mapping[int, tuple[time, time]] = field(
        default_factory=lambda: dict(NTNU_MAIN_PERIODS),
    )

    def sync(self, version: TimetableVersion) -> SyncReport:
        lines: list[str] = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            f"PRODID:{self.prodid}",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            f"X-WR-CALNAME:NTNU {self.semester_label} {version.version_id}",
        ]
        events_written = 0
        now_stamp = datetime.now().strftime("%Y%m%dT%H%M%SZ")

        for code in version.course_codes:
            course = self.course_lookup.get(code)
            if course is None:
                continue
            for slot in course.timeslots:
                window = _resolve_window(slot, self.period_windows)
                if window is None:
                    # Wall clock unknown for this slot — skip rather
                    # than emit a degenerate event. Callers can supply
                    # an extended ``period_windows`` to recover the
                    # missing rows.
                    continue
                start, end = window
                first_event_date = (
                    self.semester_start_monday + timedelta(days=slot.day - 1)
                )
                dtstart = self._fmt(first_event_date, start)
                dtend = self._fmt(first_event_date, end)
                summary = f"{course.name} ({course.code})"
                lines.extend([
                    "BEGIN:VEVENT",
                    f"UID:{uuid.uuid4()}@coursehub",
                    f"DTSTAMP:{now_stamp}",
                    f"DTSTART;TZID={self.tz_name}:{dtstart}",
                    f"DTEND;TZID={self.tz_name}:{dtend}",
                    f"SUMMARY:{self._escape(summary)}",
                    f"RRULE:FREQ=WEEKLY;COUNT={self.week_count}",
                    "END:VEVENT",
                ])
                events_written += 1

        lines.append("END:VCALENDAR")
        payload = "\r\n".join(lines) + "\r\n"
        return SyncReport(
            adapter_name=self.name,
            success=True,
            message=f"Produced .ics with {events_written} events.",
            event_count=events_written,
            payload=payload,
        )

    @staticmethod
    def _fmt(d: date, t: time) -> str:
        # RFC 5545 local datetime: YYYYMMDDTHHMMSS (no Z when paired with TZID).
        return f"{d.strftime('%Y%m%d')}T{t.strftime('%H%M%S')}"

    @staticmethod
    def _escape(value: str) -> str:
        # RFC 5545 §3.3.11 — escape commas, semicolons, and newlines in
        # TEXT-typed values. Keeping it conservative since course names
        # rarely contain these but the spec is strict.
        return (
            value.replace("\\", "\\\\")
            .replace(",", "\\,")
            .replace(";", "\\;")
            .replace("\n", "\\n")
        )
