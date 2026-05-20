"""Tests for TimeSlot (domain/core/timeslot.py)."""
from datetime import time

import pytest

from domain.core.timeslot import TimeSlot, WeekParity


def _slot(day: int, period: int, week: WeekParity = WeekParity.BOTH) -> TimeSlot:
    return TimeSlot(day=day, period=period, week_parity=week)


def test_same_day_same_period_overlaps() -> None:
    a = _slot(1, 3)
    b = _slot(1, 3)
    assert a.overlaps(b) is True


def test_different_day_does_not_overlap() -> None:
    assert _slot(1, 3).overlaps(_slot(2, 3)) is False


def test_different_period_does_not_overlap() -> None:
    assert _slot(1, 3).overlaps(_slot(1, 4)) is False


def test_odd_and_even_week_do_not_overlap() -> None:
    assert _slot(1, 3, WeekParity.ODD).overlaps(_slot(1, 3, WeekParity.EVEN)) is False


def test_odd_and_both_overlap() -> None:
    assert _slot(1, 3, WeekParity.ODD).overlaps(_slot(1, 3, WeekParity.BOTH)) is True


def test_invalid_day_rejected() -> None:
    with pytest.raises(ValueError):
        TimeSlot(day=0, period=3, week_parity=WeekParity.BOTH)
    with pytest.raises(ValueError):
        TimeSlot(day=8, period=3, week_parity=WeekParity.BOTH)


def test_weekend_days_accepted() -> None:
    # NTNU's in-service / EMBA classes schedule on Sat / Sun; the
    # domain must accept these even though the UC-1 grid template
    # only paints Mon-Fri.
    TimeSlot(day=6, period=3)
    TimeSlot(day=7, period=3)


def test_invalid_period_rejected() -> None:
    with pytest.raises(ValueError):
        TimeSlot(day=1, period=0, week_parity=WeekParity.BOTH)
    with pytest.raises(ValueError):
        TimeSlot(day=1, period=16, week_parity=WeekParity.BOTH)


def test_repr_is_human_readable() -> None:
    s = _slot(3, 5)
    assert "週三" in repr(s)
    assert "5" in repr(s)


# ---------------------------------------------------------------------------
# Multi-school behavior
# ---------------------------------------------------------------------------


def _ntnu_p1() -> TimeSlot:
    """NTNU period 1 = 08:10–09:00."""
    return TimeSlot.with_window(
        day=1, period=1, school="ntnu",
        period_code="1",
        start_time=time(8, 10), end_time=time(9, 0),
    )


def _nccu_p1() -> TimeSlot:
    """A different school's period 1 = 08:00–08:50 (overlaps NTNU p1)."""
    return TimeSlot.with_window(
        day=1, period=1, school="nccu",
        period_code="1",
        start_time=time(8, 0), end_time=time(8, 50),
    )


def _nccu_p2_late() -> TimeSlot:
    """A different school's period that ends BEFORE NTNU p1 starts."""
    return TimeSlot.with_window(
        day=1, period=2, school="nccu",
        period_code="2",
        start_time=time(7, 0), end_time=time(8, 0),
    )


def test_same_school_falls_back_to_period_int() -> None:
    """Within one school the cheap (day, period) tuple wins."""
    a = TimeSlot(day=1, period=3, school="ntnu")
    b = TimeSlot(day=1, period=3, school="ntnu")
    c = TimeSlot(day=1, period=4, school="ntnu")
    assert a.overlaps(b) is True
    assert a.overlaps(c) is False


def test_cross_school_wall_clock_overlap_detected() -> None:
    """Two different schools' "period 1" both start the morning but
    NTNU's window (08:10-09:00) and NCCU's (08:00-08:50) overlap from
    08:10-08:50, so the slots conflict."""
    assert _ntnu_p1().overlaps(_nccu_p1()) is True


def test_cross_school_non_overlapping_wall_clock_does_not_conflict() -> None:
    """Same period integer (=1) but the NCCU slot ends at 08:00 just
    as NTNU's begins at 08:10 — there is no real-time overlap so the
    cross-school comparison must report False, even though period
    integers match."""
    assert _ntnu_p1().overlaps(_nccu_p2_late()) is False


def test_cross_school_without_wall_clock_is_conservative_false() -> None:
    """If neither slot has wall-clock metadata, the period integers are
    school-local and not comparable. The slot must NOT report an
    overlap (false positives are worse than false negatives for the
    conflict UI)."""
    a = TimeSlot(day=1, period=1, school="ntnu")
    b = TimeSlot(day=1, period=1, school="nccu")
    assert a.overlaps(b) is False


def test_with_window_factory_validates_interval() -> None:
    with pytest.raises(ValueError):
        TimeSlot.with_window(
            day=1, period=1, school="ntnu",
            start_time=time(9, 0), end_time=time(8, 0),
        )


def test_partial_wall_clock_rejected() -> None:
    with pytest.raises(ValueError):
        TimeSlot(day=1, period=1, start_time=time(9, 0))


def test_repr_includes_school_and_period_code() -> None:
    s = TimeSlot.with_window(
        day=1, period=11, school="ntnu",
        period_code="A",
        start_time=time(18, 40), end_time=time(19, 30),
    )
    rendered = repr(s)
    assert "ntnu" in rendered
    assert "A" in rendered  # period_code wins over the raw period int
