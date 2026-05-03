"""Shared domain fixtures (no Django)."""
import pytest

from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot


@pytest.fixture
def teacher() -> Teacher:
    return Teacher(name="林軒田", email="lin@ntnu.edu.tw", department="CSIE", title="教授")


@pytest.fixture
def slot_mon_3() -> TimeSlot:
    return TimeSlot(day=1, period=3)


@pytest.fixture
def slot_mon_4() -> TimeSlot:
    return TimeSlot(day=1, period=4)


@pytest.fixture
def slot_tue_3() -> TimeSlot:
    return TimeSlot(day=2, period=3)
