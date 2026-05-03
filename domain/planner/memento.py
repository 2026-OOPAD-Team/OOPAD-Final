"""TimetableMemento — Memento Pattern for undo/redo.

Captures a snapshot of all TimetableVersions plus which one is active.
TimetablePlanner pushes Mementos onto an undo stack; undo() pops and restores.

Owner: 黃以謙 + 張呈義 (Group B+D+F, UC-5)
"""
from __future__ import annotations

from dataclasses import dataclass

from domain.planner.timetable_version import TimetableVersion


@dataclass(frozen=True)
class TimetableMemento:
    """Frozen snapshot of all versions + the active one."""

    versions: tuple[TimetableVersion, ...]
    active_version_id: str

    def get_active(self) -> TimetableVersion:
        """Return the active TimetableVersion. Raises KeyError if not found."""
        for v in self.versions:
            if v.version_id == self.active_version_id:
                return v
        raise KeyError(f"active_version_id {self.active_version_id!r} not in versions")
