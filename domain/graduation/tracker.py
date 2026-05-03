"""GraduationTracker ABC + DeficitReport.

Group C entry point. Used by Group B+D+F's TimetablePlanner via
the cross-group contract — see tests/contracts/test_planner_graduation.py.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.planner.timetable_version import TimetableVersion


@dataclass(frozen=True)
class DeficitReport:
    """Per-identity remaining credits + overall feasibility."""

    per_identity: dict[str, int]  # identity name → credits still needed
    can_graduate: bool


class GraduationTracker(ABC):
    """Aggregate the credit deficit for a student across all their identities."""

    @abstractmethod
    def evaluate(self, version: TimetableVersion) -> DeficitReport:
        """Compute the deficit assuming the student takes ``version``.

        Owner: 蔡政翰
        """
