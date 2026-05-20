"""TimeSlot — atomic scheduling unit (one weekday × one period × week parity).

Multi-school note
-----------------
Different schools number their class periods differently — NTNU period 1 is
08:10–09:00 while NCCU period 1 is 08:00–08:50, and Linkou campus periods
do not align with main-campus periods even within NTNU. To stay correct
across schools, ``TimeSlot`` carries:

- ``period``: integer index within its own school's schedule (1..15 for NTNU
  main where 11..15 = A..E). This stays the local identifier.
- ``period_code``: optional human-readable code ("3", "A", "B2"). Empty when
  callers only know the integer.
- ``school``: which school's schedule defines ``period`` / ``period_code``.
  Defaults to ``"ntnu"`` so existing single-school code keeps working.
- ``start_time`` / ``end_time``: optional wall-clock window. When two slots
  belong to different schools they are compared by wall-clock overlap;
  within the same school the cheaper ``(day, period)`` tuple comparison
  still wins.

The factory ``TimeSlot.with_window(...)`` builds a slot that knows its wall
clock; callers without that information keep using the plain constructor
and get same-school semantics for free.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import time
from enum import Enum


class WeekParity(Enum):
    """Single / double-week scheduling. ``BOTH`` = every week (default)."""

    BOTH = "both"
    ODD = "odd"
    EVEN = "even"


_DAY_LABELS = {
    1: "週一", 2: "週二", 3: "週三", 4: "週四", 5: "週五",
    6: "週六", 7: "週日",
}


@dataclass(frozen=True)
class TimeSlot:
    """A single weekday × period × parity tuple.

    Args:
        day: 1 (Monday) – 7 (Sunday). NTNU's in-service / EMBA programs
            schedule weekend classes, so the week needs the full range
            even though the UC-1 grid template only renders Mon–Fri.
        period: 1 – 15 (school's local period index).
        week_parity: BOTH / ODD / EVEN.
        school: short school identifier — ``"ntnu"`` by default. Two slots
            with the same school fall back to ``(day, period)`` comparison;
            slots from different schools require wall-clock data.
        period_code: optional period code as the school spells it ("3", "A").
            Pure metadata — never used for overlap. Empty string means the
            caller did not know.
        start_time / end_time: optional wall-clock window. When present on
            both slots and the schools differ, ``overlaps()`` falls back to
            ``[start, end)`` interval overlap on the same day.
    """

    day: int
    period: int
    week_parity: WeekParity = WeekParity.BOTH
    school: str = "ntnu"
    period_code: str = ""
    start_time: time | None = field(default=None)
    end_time: time | None = field(default=None)

    def __post_init__(self) -> None:
        if not 1 <= self.day <= 7:
            raise ValueError(f"day must be in 1..7, got {self.day}")
        if not 1 <= self.period <= 15:
            raise ValueError(f"period must be in 1..15, got {self.period}")
        if (self.start_time is None) != (self.end_time is None):
            raise ValueError(
                "start_time and end_time must be supplied together "
                f"(got start={self.start_time!r}, end={self.end_time!r})"
            )
        if (
            self.start_time is not None
            and self.end_time is not None
            and self.start_time >= self.end_time
        ):
            raise ValueError(
                f"start_time {self.start_time} must precede end_time {self.end_time}"
            )

    @classmethod
    def with_window(
        cls,
        *,
        day: int,
        period: int,
        start_time: time,
        end_time: time,
        school: str = "ntnu",
        period_code: str = "",
        week_parity: WeekParity = WeekParity.BOTH,
    ) -> TimeSlot:
        """Build a slot with an explicit wall-clock window.

        Use this when materializing slots from an authoritative source
        such as ``SchoolPeriodSchedule`` so cross-school overlap checks
        can use real time intervals rather than ambiguous period
        integers.
        """
        return cls(
            day=day,
            period=period,
            week_parity=week_parity,
            school=school,
            period_code=period_code,
            start_time=start_time,
            end_time=end_time,
        )

    @property
    def has_wall_clock(self) -> bool:
        return self.start_time is not None and self.end_time is not None

    def overlaps(self, other: TimeSlot) -> bool:
        """Return True iff this slot conflicts with ``other``.

        Resolution rules, in order:

        1. Different weekday → never overlap.
        2. Incompatible parity → never overlap.
        3. Same school → identical ``period`` integer overlaps.
        4. Different schools, both have wall-clock → ``[start, end)``
           intervals on the same day overlap.
        5. Different schools, no wall-clock → conservative ``False``.
           This branch should not occur in production code because
           import_data populates wall-clock from
           ``SchoolPeriodSchedule``; the guard prevents wrong answers
           if a caller hand-builds a degenerate slot.
        """
        if self.day != other.day:
            return False
        if not self._parity_overlaps(other.week_parity):
            return False

        if self.school == other.school:
            return self.period == other.period

        if self.has_wall_clock and other.has_wall_clock:
            return self._intervals_overlap(other)

        # Cross-school but no wall-clock metadata to disambiguate. The
        # period integer is school-local and not comparable.
        return False

    def _intervals_overlap(self, other: TimeSlot) -> bool:
        assert self.start_time is not None and self.end_time is not None
        assert other.start_time is not None and other.end_time is not None
        return self.start_time < other.end_time and other.start_time < self.end_time

    def _parity_overlaps(self, other: WeekParity) -> bool:
        if self.week_parity == WeekParity.BOTH or other == WeekParity.BOTH:
            return True
        return self.week_parity == other

    def with_resolved_window(
        self, start_time: time, end_time: time, *, school: str | None = None,
    ) -> TimeSlot:
        """Return a copy with wall-clock filled in.

        Useful when a caller starts with a plain ``(day, period)`` slot
        and later looks up the schedule to populate absolute times.
        """
        return replace(
            self,
            school=school if school is not None else self.school,
            start_time=start_time,
            end_time=end_time,
        )

    def __repr__(self) -> str:
        parity = "" if self.week_parity == WeekParity.BOTH else f"({self.week_parity.value})"
        code = self.period_code or str(self.period)
        return f"TimeSlot[{self.school}/{_DAY_LABELS[self.day]} 第{code}節{parity}]"
