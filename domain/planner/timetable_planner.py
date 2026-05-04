"""TimetablePlanner — multi-version planner with undo/redo.

UC-3: build candidate buckets and enumerate conflict-free combinations.
UC-4: side-by-side compare (uses save_version + caller picks 2-3).
UC-5: undo / redo via Memento stack.

Owner: 黃以謙 + 張呈義 (Group B+D+F)
Depends on: domain.graduation.tracker.GraduationTracker (cross-group, see contract)
"""
from __future__ import annotations

import itertools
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
        self._active_version_id: str | None = None

    def add_candidate(self, slot_key: str, course: BaseCourse) -> None:
        """UC-3 step 1: add a candidate course to a slot bucket.

        Each slot may hold up to 5 candidates (NFR — combination explosion guard).
        NOTE: call self._undo_stack.append(self._capture_memento()) BEFORE
        mutating state so undo() can restore the pre-add snapshot.
        Owner: 張呈義
        """
        raise NotImplementedError("UC-3 待 張呈義 實作")

    def generate_combinations(self) -> list[TimetableVersion]:
        """UC-3 step 2: enumerate all conflict-free combinations of candidates.

        Each slot bucket contributes 0 or 1 chosen course (None = skip).
        Uses itertools.product over buckets to form the cartesian product.
        Filters out any combination that has pairwise time conflicts, including
        conflicts with already-enrolled courses on the student.

        Returns:
            All TimetableVersion objects whose courses do not pairwise conflict.
            Returns a single version with no courses if there are no candidates.

        Performance: must complete in < 2 s for <= 5 candidates per slot (NFR-3).
        See contract: tests/contracts/test_planner_graduation.py
        Owner: 黃以謙
        """
        bucket_keys = sorted(self._candidates.keys())
        bucket_choices: list[list[BaseCourse | None]] = [
            [None, *self._candidates[k]]
            for k in bucket_keys
        ]

        # When no candidates exist, itertools.product() over an empty list
        # yields exactly one empty tuple -- which maps to one empty version.
        versions: list[TimetableVersion] = []
        for idx, picks in enumerate(itertools.product(*bucket_choices)):
            chosen = [c for c in picks if c is not None]
            all_courses = [*self.student.enrolled_courses, *chosen]
            if self._has_no_conflicts(all_courses):
                version = TimetableVersion(
                    version_id=f"v{idx + 1}",
                    course_codes=tuple(c.code for c in all_courses),
                )
                versions.append(version)
        return versions

    def _has_no_conflicts(self, courses: list[BaseCourse]) -> bool:
        """Return True iff no two courses in the list share a timeslot."""
        return all(not a.conflicts(b) for a, b in itertools.combinations(courses, 2))

    def save_version(self, version: TimetableVersion) -> None:
        """Persist a version.

        NOTE: call self._undo_stack.append(self._capture_memento()) BEFORE
        mutating _versions so undo() can restore the pre-save snapshot.
        Owner: 張呈義
        """
        raise NotImplementedError("UC-3 待 張呈義 實作")

    # ---------------------------------------------------------------------------
    # UC-5 Memento helpers (黃以謙)
    # ---------------------------------------------------------------------------

    def _capture_memento(self) -> TimetableMemento:
        """Snapshot current _versions + _active_version_id into a TimetableMemento.

        Call this BEFORE any state-mutating operation (add_candidate, save_version)
        so the pre-mutation state can be restored by undo().
        """
        return TimetableMemento(
            versions=tuple(self._versions),
            active_version_id=self._active_version_id or "",
        )

    def _restore_memento(self, memento: TimetableMemento) -> None:
        """Restore planner state from a TimetableMemento snapshot."""
        self._versions = list(memento.versions)
        self._active_version_id = memento.active_version_id or None

    def undo(self) -> TimetableVersion:
        """UC-5: pop last memento, push current to redo stack, return restored version.

        Raises:
            IndexError: if undo stack is empty.

        Owner: 黃以謙
        """
        if not self._undo_stack:
            raise IndexError("undo stack is empty")
        self._redo_stack.append(self._capture_memento())
        memento = self._undo_stack.pop()
        self._restore_memento(memento)
        return memento.get_active()

    def redo(self) -> TimetableVersion:
        """UC-5: inverse of undo — reapply the most recently undone action.

        Raises:
            IndexError: if redo stack is empty.

        Owner: 黃以謙
        """
        if not self._redo_stack:
            raise IndexError("redo stack is empty")
        self._undo_stack.append(self._capture_memento())
        memento = self._redo_stack.pop()
        self._restore_memento(memento)
        return memento.get_active()
