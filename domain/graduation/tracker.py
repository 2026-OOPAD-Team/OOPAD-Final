"""GraduationTracker ABC + DeficitReport.

Group C entry point. Used by Group B+D+F's TimetablePlanner via
the cross-group contract — see tests/contracts/test_planner_graduation.py.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING

from domain.graduation.identity_profile import IdentityProfile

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

@dataclass(frozen=True)
class SimpleGraduationTracker(GraduationTracker):
    identities: tuple[IdentityProfile, ...]
    taken_credits: dict[str, int]

    def evaluate(self, version: TimetableVersion) -> DeficitReport:
        planned_credits = self._credits_from_version(version)
        combined_credits = self.taken_credits | planned_credits

        per_identity = {
            identity.name: identity.get_deficit(combined_credits)
            for identity in self.identities
        }

        return DeficitReport(
            per_identity=per_identity,
            can_graduate=all(deficit == 0 for deficit in per_identity.values()),
        )

    def _credits_from_version(self, version: TimetableVersion) -> dict[str, int]:
        return {}
