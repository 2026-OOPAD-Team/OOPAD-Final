"""Skeleton-level tests for TimetablePlanner — ensure 張呈義's stubs still raise.

Concrete behavior tests for 黃以謙's methods live in test_timetable_planner.py.
"""
import pytest

from domain.planner.timetable_planner import TimetablePlanner


def _bare_planner() -> TimetablePlanner:
    """Construct a planner without calling __init__ to avoid tracker dependency."""
    planner = TimetablePlanner.__new__(TimetablePlanner)
    planner._candidates = {}
    planner._versions = []
    planner._undo_stack = []
    planner._redo_stack = []
    planner._active_version_id = None
    return planner


def test_add_candidate_raises_not_implemented() -> None:
    planner = _bare_planner()
    with pytest.raises(NotImplementedError, match="UC-3"):
        planner.add_candidate("mon-3", course=None)


def test_save_version_raises_not_implemented() -> None:
    from domain.planner.timetable_version import TimetableVersion

    planner = _bare_planner()
    v = TimetableVersion(version_id="v1", course_codes=())
    with pytest.raises(NotImplementedError, match="UC-3"):
        planner.save_version(v)
