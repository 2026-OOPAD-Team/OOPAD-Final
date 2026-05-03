"""ConflictDetector — pairwise timetable conflict checks.

Owner: 黃以謙 + 張呈義 (Group B+D+F)
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse


class ConflictDetector(ABC):
    """Detect time conflicts between courses."""

    @abstractmethod
    def find_conflicts(
        self, courses: list[BaseCourse]
    ) -> list[tuple[BaseCourse, BaseCourse]]:
        """Return all pairs of courses that conflict in time."""

    @abstractmethod
    def is_valid_combination(self, courses: list[BaseCourse]) -> bool:
        """Return True iff no two courses in the list conflict."""
