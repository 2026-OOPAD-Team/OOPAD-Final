"""FilterStrategy — Strategy Pattern for course filtering.

Owner: 呂益鈞 (Group A, UC-1, UC-2)
Concrete subclasses to be added by owner:
  - ConflictFilter        (UC-1: 不衝堂篩選)
  - TimeSlotGridFilter    (UC-1: 時段格子點選)
  - RatingFilter          (filter by avg rating >= N)
  - GradeDistFilter       (filter by A+ rate >= N%)
  - NLQueryCommand        (UC-2: 自然語言 -> strategy chain)
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.core.student import Student


@dataclass
class SearchContext:
    """Context passed to every strategy. Holds the student and arbitrary extras
    (slot grid selection, requested credit count, etc.)."""

    student: Student | None
    extras: dict[str, Any] = field(default_factory=dict)


class FilterStrategy(ABC):
    """Single-responsibility filter. Composable via SearchFacade."""

    @abstractmethod
    def apply(
        self, courses: list[BaseCourse], context: SearchContext
    ) -> list[BaseCourse]:
        """Return the subset of ``courses`` matching this strategy.

        Must be pure — no I/O, no mutation of inputs.
        """
