"""BaseCourse hierarchy — Inheritance Pattern (Ch.1 §9 Polymorphism).

  BaseCourse (abstract)
    ├ RequiredCourse
    ├ ElectiveCourse
    └ GeneralEduCourse

Each concrete subclass may override hooks for credit calculation, conflict
detection, and rating retrieval. Default behavior is shared in BaseCourse.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING

from domain.core.timeslot import TimeSlot

if TYPE_CHECKING:
    from domain.core.teacher import Teacher


@dataclass(frozen=True)
class GradeDist:
    """Historical grade distribution for a course offering."""

    a_plus_pct: float = 0.0
    a_pct: float = 0.0
    b_pct: float = 0.0
    c_pct: float = 0.0
    fail_pct: float = 0.0


@dataclass(frozen=True)
class BaseCourse(ABC):
    """Abstract base for all courses.

    Args:
        code: Course code (e.g. "CSIE2030").
        name: Course name (Chinese).
        credits: Credit hours (must be >= 0).
        timeslots: Tuple of TimeSlot objects this course occupies.
        prereqs: Tuple of prerequisite course codes.
        teacher: The Teacher who runs this course.
    """

    code: str
    name: str
    credits: int
    timeslots: tuple[TimeSlot, ...]
    prereqs: tuple[str, ...]
    teacher: Teacher

    def __post_init__(self) -> None:
        if self.credits < 0:
            raise ValueError(f"credits must be >= 0, got {self.credits}")
        # Force concrete subclass — abstract dataclass needs this guard.
        if type(self) is BaseCourse:
            raise TypeError("BaseCourse is abstract")

    def get_credits(self) -> int:
        return self.credits

    def conflicts(self, other: BaseCourse) -> bool:
        """Return True iff any timeslot of self overlaps any of ``other``."""
        return any(a.overlaps(b) for a in self.timeslots for b in other.timeslots)

    def get_avg_rating(self) -> float:
        """Average 4-dim rating. Default 0; concrete subclasses may override
        once a rating service is wired in (Group E).
        """
        return 0.0

    def get_grade_dist(self) -> GradeDist:
        """Historical grade distribution. Default empty; populated by
        HistoryAnalyzer (Group B+D+F)."""
        return GradeDist()

    def get_workload(self) -> float:
        """Estimated workload for this course (used by UC-1 max_workload filter).

        Default == credits. Concrete subclasses may override to account for
        category-specific load (e.g. lab courses heavier than lecture courses).
        Real workload data will be wired in once HistoryAnalyzer reports it.
        """
        return float(self.credits)

    @abstractmethod
    def category_label(self) -> str:
        """Human-readable category (Required / Elective / GenEd)."""


@dataclass(frozen=True)
class RequiredCourse(BaseCourse):
    """必修課程。"""

    def category_label(self) -> str:
        return "必修"


@dataclass(frozen=True)
class ElectiveCourse(BaseCourse):
    """選修課程。"""

    def category_label(self) -> str:
        return "選修"


@dataclass(frozen=True)
class GeneralEduCourse(BaseCourse):
    """通識課程。"""

    def category_label(self) -> str:
        return "通識"
