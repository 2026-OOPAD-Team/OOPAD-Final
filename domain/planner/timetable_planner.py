"""TimetablePlanner — multi-version planner with undo/redo.

UC-3: build candidate buckets and enumerate conflict-free combinations.
UC-4: side-by-side compare (uses save_version + caller picks 2-3).
UC-5: undo / redo via Memento stack.

Owner: 黃以謙 + 張呈義 (Group B+D+F)
Depends on: domain.graduation.tracker.GraduationTracker (cross-group, see contract)
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from domain.planner.memento import TimetableMemento
from domain.planner.timetable_version import TimetableVersion

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.core.student import Student
    from domain.graduation.tracker import GraduationTracker


class TimetablePlanner:
    """Aggregate root for UC-3 / UC-4 / UC-5.

    Args:
        student: The owning student.
        tracker: Cross-group dependency. See tests/contracts/.
    """

    def __init__(self, student: Student, tracker: GraduationTracker) -> None:
        self.student = student
        self.tracker = tracker
        self._candidates: dict[str, list[BaseCourse]] = {}
        self._versions: list[TimetableVersion] = []
        self._undo_stack: list[TimetableMemento] = []
        self._redo_stack: list[TimetableMemento] = []

    def add_candidate(self, slot_key: str, course: BaseCourse) -> None:
        """UC-3 step 1: add a candidate course to a slot bucket.

        Each slot may hold up to 5 candidates (NFR — combination explosion guard).
        Owner: 張呈義
        """
        raise NotImplementedError("UC-3 待 張呈義 實作")

    def generate_combinations(self) -> list[TimetableVersion]:
        """UC-3 step 2: enumerate all conflict-free combinations of candidates.

        Returns:
            All TimetableVersion objects whose courses do not pairwise conflict.
            Empty list if no valid combination exists.

        Performance: must complete in < 2 s for ≤ 5 candidates per slot (NFR-3).
        See contract: tests/contracts/test_planner_graduation.py
        Owner: 黃以謙
        """
        raise NotImplementedError("UC-3 待 黃以謙 實作")

    def save_version(self, version: TimetableVersion) -> None:
        """Persist a version. Owner: 張呈義"""
        raise NotImplementedError("UC-3 待 張呈義 實作")

    def undo(self) -> TimetableVersion:
        """UC-5: pop last memento, push current to redo stack, return restored version.

        Raises:
            IndexError: if undo stack is empty.

        Owner: 黃以謙
        """
        raise NotImplementedError("UC-5 待 黃以謙 實作")

    def redo(self) -> TimetableVersion:
        """UC-5: inverse of undo. Owner: 黃以謙"""
        raise NotImplementedError("UC-5 待 黃以謙 實作")
