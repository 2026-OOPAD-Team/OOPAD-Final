"""Skeleton-level tests for TimetablePlanner — ensure signatures + stub raise.

Concrete behavior tests are added by 黃以謙 + 張呈義 when they implement.
"""
import pytest

from domain.planner.timetable_planner import TimetablePlanner


def test_add_candidate_raises_not_implemented() -> None:
    planner = TimetablePlanner.__new__(TimetablePlanner)
    planner._candidates = {}
    planner._versions = []
    planner._undo_stack = []
    planner._redo_stack = []
    with pytest.raises(NotImplementedError, match="UC-3"):
        planner.add_candidate("mon-3", course=None)


def test_generate_combinations_raises_not_implemented() -> None:
    planner = TimetablePlanner.__new__(TimetablePlanner)
    planner._candidates = {}
    planner._versions = []
    planner._undo_stack = []
    planner._redo_stack = []
    with pytest.raises(NotImplementedError, match="UC-3"):
        planner.generate_combinations()


def test_undo_raises_not_implemented() -> None:
    planner = TimetablePlanner.__new__(TimetablePlanner)
    planner._candidates = {}
    planner._versions = []
    planner._undo_stack = []
    planner._redo_stack = []
    with pytest.raises(NotImplementedError, match="UC-5"):
        planner.undo()
