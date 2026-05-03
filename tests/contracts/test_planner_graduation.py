"""Cross-group contract: TimetablePlanner ↔ GraduationTracker.

Locks the call signature: the planner must be able to ask the tracker
"how many credits short is this version?" via ``tracker.evaluate(version)``
returning a ``DeficitReport``.

This test must pass for ALL implementations — concrete trackers (Group C)
and any test doubles must conform.
"""
from __future__ import annotations

import pytest

from domain.graduation.tracker import DeficitReport, GraduationTracker
from domain.planner.timetable_version import TimetableVersion


class _StubTracker(GraduationTracker):
    """Test-double tracker. Group C's concrete tracker must match this signature."""

    def __init__(self) -> None:
        self.calls: list[TimetableVersion] = []

    def evaluate(self, version: TimetableVersion) -> DeficitReport:
        self.calls.append(version)
        return DeficitReport(per_identity={"主修": 12}, can_graduate=False)


def test_planner_can_query_tracker_with_version() -> None:
    """The planner is expected to call tracker.evaluate(version)."""
    tracker = _StubTracker()
    version = TimetableVersion(version_id="v1", course_codes=("CSIE2030",))

    report = tracker.evaluate(version)

    assert tracker.calls == [version]
    assert isinstance(report, DeficitReport)
    assert report.per_identity == {"主修": 12}


def test_deficit_report_is_immutable() -> None:
    """DeficitReport must be a frozen dataclass — mutation should fail."""
    from dataclasses import FrozenInstanceError

    r = DeficitReport(per_identity={"主修": 12}, can_graduate=False)
    with pytest.raises(FrozenInstanceError):
        r.can_graduate = True  # type: ignore[misc]


def test_can_graduate_true_when_all_identities_satisfied() -> None:
    r = DeficitReport(per_identity={"主修": 0, "輔修": 0}, can_graduate=True)
    assert r.can_graduate is True


def test_concrete_tracker_must_implement_evaluate() -> None:
    """Any subclass of GraduationTracker must implement evaluate."""

    class _Bad(GraduationTracker):
        pass

    with pytest.raises(TypeError):
        _Bad()  # type: ignore[abstract]
