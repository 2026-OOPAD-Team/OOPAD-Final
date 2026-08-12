"""UC-16 calendar-sync adapter tests.

Both concrete adapters are pure-Python (no Django, no network) so the
tests just build a fake course lookup, hand each adapter a
``TimetableVersion``, and assert the shape of the report.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pytest

from domain.core.timeslot import TimeSlot
from domain.personalization.calendar_sync import (
    NTNU_MAIN_PERIODS,
    CalendarSyncAdapter,
    ConsoleCalendarSyncAdapter,
    IcsExportAdapter,
    SyncReport,
)
from domain.planner.timetable_version import TimetableVersion

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@dataclass
class _StubCourse:
    """Minimal duck-typed BaseCourse the adapters consume."""

    code: str
    name: str
    timeslots: list[TimeSlot]


@pytest.fixture
def lookup() -> dict[str, _StubCourse]:
    return {
        "CSIE2030": _StubCourse(
            code="CSIE2030",
            name="資料結構",
            timeslots=[
                TimeSlot(day=1, period=3),
                TimeSlot(day=3, period=5),
            ],
        ),
        "GETW1101": _StubCourse(
            code="GETW1101",
            name="藝術與生活",
            timeslots=[TimeSlot(day=5, period=11)],  # A
        ),
    }


@pytest.fixture
def version() -> TimetableVersion:
    return TimetableVersion(
        version_id="demo-v1",
        course_codes=("CSIE2030", "GETW1101"),
    )


# ---------------------------------------------------------------------------
# Console adapter
# ---------------------------------------------------------------------------


class TestConsoleAdapter:
    def test_emits_one_log_line_per_slot(self, lookup, version) -> None:
        adapter = ConsoleCalendarSyncAdapter(course_lookup=lookup)
        report = adapter.sync(version)
        # 2 slots for CSIE2030 + 1 slot for GETW1101 = 3 events.
        assert report.event_count == 3
        assert len(adapter.log) == 3
        assert all("demo-v1" in line for line in adapter.log)

    def test_skips_unknown_course_codes(self, lookup) -> None:
        version = TimetableVersion(
            version_id="demo-v2",
            course_codes=("CSIE2030", "MISSING"),
        )
        adapter = ConsoleCalendarSyncAdapter(course_lookup=lookup)
        report = adapter.sync(version)
        assert report.event_count == 2  # MISSING silently skipped
        assert report.success is True

    def test_report_carries_adapter_name(self, lookup, version) -> None:
        adapter = ConsoleCalendarSyncAdapter(course_lookup=lookup)
        report = adapter.sync(version)
        assert report.adapter_name == "console"


# ---------------------------------------------------------------------------
# ICS adapter
# ---------------------------------------------------------------------------


class TestIcsAdapter:
    def test_payload_is_valid_ics_envelope(self, lookup, version) -> None:
        adapter = IcsExportAdapter(
            course_lookup=lookup,
            semester_label="114-1",
            semester_start_monday=date(2025, 9, 1),
        )
        report = adapter.sync(version)
        assert report.success is True
        assert report.payload.startswith("BEGIN:VCALENDAR\r\n")
        assert report.payload.rstrip().endswith("END:VCALENDAR")
        assert "VERSION:2.0" in report.payload
        assert "RRULE:FREQ=WEEKLY;COUNT=18" in report.payload

    def test_one_vevent_per_known_slot(self, lookup, version) -> None:
        adapter = IcsExportAdapter(
            course_lookup=lookup,
            semester_label="114-1",
            semester_start_monday=date(2025, 9, 1),
        )
        report = adapter.sync(version)
        # 3 slots all map to NTNU_MAIN_PERIODS → 3 VEVENT blocks.
        assert report.event_count == 3
        assert report.payload.count("BEGIN:VEVENT") == 3
        assert report.payload.count("END:VEVENT") == 3

    def test_period_to_clock_mapping_matches_ntnu(self, lookup, version) -> None:
        """Period 3 → 10:20–11:10 on the NTNU main-campus schedule."""
        adapter = IcsExportAdapter(
            course_lookup=lookup,
            semester_label="114-1",
            semester_start_monday=date(2025, 9, 1),  # a Monday
        )
        report = adapter.sync(version)
        # CSIE2030 slot 1 = (day=1, period=3) → 2025-09-01 10:20-11:10.
        assert "DTSTART;TZID=Asia/Taipei:20250901T102000" in report.payload
        assert "DTEND;TZID=Asia/Taipei:20250901T111000" in report.payload

    def test_special_chars_in_course_name_are_escaped(self, version) -> None:
        course = _StubCourse(
            code="X1",
            name="A, B; C\nD",
            timeslots=[TimeSlot(day=1, period=1)],
        )
        adapter = IcsExportAdapter(
            course_lookup={"X1": course},
            semester_label="114-1",
            semester_start_monday=date(2025, 9, 1),
        )
        report = adapter.sync(
            TimetableVersion(version_id="t", course_codes=("X1",))
        )
        # Each special char must be escaped per RFC 5545 §3.3.11.
        assert "SUMMARY:A\\, B\\; C\\nD" in report.payload

    def test_skips_slot_outside_ntnu_period_map(self, lookup) -> None:
        # Period 15 = "E" — valid TimeSlot, not in the NTNU_MAIN_PERIODS
        # map (the main-campus schedule ends at "D" = period 14).
        course = _StubCourse(
            code="WEIRD",
            name="某課",
            timeslots=[TimeSlot(day=1, period=15)],
        )
        adapter = IcsExportAdapter(
            course_lookup={**lookup, "WEIRD": course},
            semester_label="114-1",
            semester_start_monday=date(2025, 9, 1),
        )
        report = adapter.sync(
            TimetableVersion(version_id="t", course_codes=("CSIE2030", "WEIRD")),
        )
        # CSIE2030 still contributes 2 events; WEIRD silently dropped.
        assert report.event_count == 2


# ---------------------------------------------------------------------------
# ABC compliance
# ---------------------------------------------------------------------------


def test_both_adapters_are_calendar_sync_subclasses(lookup) -> None:
    """Adapter pattern smoke: both shipped adapters honor the ABC."""
    console = ConsoleCalendarSyncAdapter(course_lookup=lookup)
    ics = IcsExportAdapter(
        course_lookup=lookup,
        semester_label="114-1",
        semester_start_monday=date(2025, 9, 1),
    )
    assert isinstance(console, CalendarSyncAdapter)
    assert isinstance(ics, CalendarSyncAdapter)


def test_sync_report_dataclass_shape() -> None:
    """Defensive smoke for the new SyncReport return type."""
    r = SyncReport(adapter_name="x", success=True, message="hi", event_count=1)
    assert r.event_count == 1
    assert r.payload == ""  # default


def test_ntnu_period_map_covers_0_to_d() -> None:
    """NTNU schedule = 0 + 1..10 + A..D = 15 codes; map covers periods 1..14
    (period 0 / 15 = unused / E)."""
    assert min(NTNU_MAIN_PERIODS) == 1
    assert max(NTNU_MAIN_PERIODS) == 14
