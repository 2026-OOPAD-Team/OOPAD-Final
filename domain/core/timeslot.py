"""TimeSlot — atomic scheduling unit (one weekday × one period × week parity).

NTNU course periods: 1–15 (08:10 ~ 22:00).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class WeekParity(Enum):
    """Single / double-week scheduling. ``BOTH`` = every week (default)."""

    BOTH = "both"
    ODD = "odd"
    EVEN = "even"


_DAY_LABELS = {1: "週一", 2: "週二", 3: "週三", 4: "週四", 5: "週五"}


@dataclass(frozen=True)
class TimeSlot:
    """A single weekday × period × parity tuple.

    Args:
        day: 1 (Monday) – 5 (Friday).
        period: 1 – 15 (NTNU period number).
        week_parity: BOTH / ODD / EVEN.
    """

    day: int
    period: int
    week_parity: WeekParity = WeekParity.BOTH

    def __post_init__(self) -> None:
        if not 1 <= self.day <= 5:
            raise ValueError(f"day must be in 1..5, got {self.day}")
        if not 1 <= self.period <= 15:
            raise ValueError(f"period must be in 1..15, got {self.period}")

    def overlaps(self, other: TimeSlot) -> bool:
        """Return True if this slot conflicts with ``other``.

        Two slots overlap iff same day, same period, and parities are compatible
        (both BOTH, both same, or one is BOTH).
        """
        if self.day != other.day or self.period != other.period:
            return False
        return self._parity_overlaps(other.week_parity)

    def _parity_overlaps(self, other: WeekParity) -> bool:
        if self.week_parity == WeekParity.BOTH or other == WeekParity.BOTH:
            return True
        return self.week_parity == other

    def __repr__(self) -> str:
        parity = "" if self.week_parity == WeekParity.BOTH else f"({self.week_parity.value})"
        return f"TimeSlot[{_DAY_LABELS[self.day]} 第{self.period}節{parity}]"
