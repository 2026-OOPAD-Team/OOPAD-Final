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


class ConflictFilter(FilterStrategy):
    """UC-1: Remove courses conflicting with student's existing schedule."""

    def apply(
        self, courses: list[BaseCourse], context: SearchContext
    ) -> list[BaseCourse]:
        """Filter out courses that conflict with enrolled_courses."""
        if context.student is None or not context.student.enrolled_courses:
            return courses

        enrolled_slots = {
            (slot.day, slot.period)
            for course in context.student.enrolled_courses
            for slot in course.timeslots
        }

        result = []
        for c in courses:
            has_conflict = any(
                (slot.day, slot.period) in enrolled_slots
                for slot in c.timeslots
            )
            if not has_conflict:
                result.append(c)
        return result


class TimeSlotGridFilter(FilterStrategy):
    """UC-1: Keep only courses matching selected time slots."""

    def apply(
        self, courses: list[BaseCourse], context: SearchContext
    ) -> list[BaseCourse]:
        """Filter by selected time slots from grid."""
        selected_slots = context.extras.get("selected_slots", [])
        if not selected_slots:
            return courses

        selected_set = {(slot.day, slot.period) for slot in selected_slots}
        result = []
        for c in courses:
            if any((slot.day, slot.period) in selected_set for slot in c.timeslots):
                result.append(c)
        return result


class RatingFilter(FilterStrategy):
    """Filter courses by minimum average rating."""

    def apply(
        self, courses: list[BaseCourse], context: SearchContext
    ) -> list[BaseCourse]:
        """Filter by min_rating threshold."""
        min_rating = context.extras.get("min_rating")
        if min_rating is None:
            return courses

        result = []
        for c in courses:
            if c.get_avg_rating() >= min_rating:
                result.append(c)
        return result


class GradeDistFilter(FilterStrategy):
    """Filter courses by minimum A+ percentage."""

    def apply(
        self, courses: list[BaseCourse], context: SearchContext
    ) -> list[BaseCourse]:
        """Filter by min_a_plus_pct threshold."""
        min_a_plus_pct = context.extras.get("min_a_plus_pct")
        if min_a_plus_pct is None:
            return courses

        result = []
        for c in courses:
            # Get A+ percentage from grade_dist
            a_plus_pct = c.grade_dist.get("A+", 0)
            if a_plus_pct >= min_a_plus_pct:
                result.append(c)
        return result


class NLQueryCommand(FilterStrategy):
    """Pass"""
