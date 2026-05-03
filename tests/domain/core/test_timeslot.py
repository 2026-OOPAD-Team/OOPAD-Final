"""Tests for TimeSlot (domain/core/timeslot.py)."""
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
        TimeSlot(day=6, period=3, week_parity=WeekParity.BOTH)


def test_invalid_period_rejected() -> None:
    with pytest.raises(ValueError):
        TimeSlot(day=1, period=0, week_parity=WeekParity.BOTH)
    with pytest.raises(ValueError):
        TimeSlot(day=1, period=16, week_parity=WeekParity.BOTH)


def test_repr_is_human_readable() -> None:
    s = _slot(3, 5)
    assert "週三" in repr(s)
    assert "5" in repr(s)
