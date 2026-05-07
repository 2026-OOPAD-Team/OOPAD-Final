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
            # Get A+ percentage from grade distribution
            grade_dist = c.get_grade_dist()
            
            # Try to get a_plus_pct as a numeric value
            try:
                if hasattr(grade_dist, 'a_plus_pct'):
                    # GradeDist dataclass
                    a_plus_pct = float(grade_dist.a_plus_pct) if grade_dist.a_plus_pct is not None else 0
                elif isinstance(grade_dist, dict) and "A+" in grade_dist:
                    # Legacy dict format (for tests)
                    a_plus_pct = float(grade_dist["A+"])
                else:
                    a_plus_pct = 0
                
                if a_plus_pct >= min_a_plus_pct:
                    result.append(c)
            except (TypeError, ValueError):
                # If comparison fails, skip this course
                pass
            
        return result


class DepartmentFilter(FilterStrategy):
    """Filter courses by department."""

    def apply(
        self, courses: list[BaseCourse], context: SearchContext
    ) -> list[BaseCourse]:
        """Filter by department code (cs, math, general)."""
        department = context.extras.get("department")
        if department is None:
            return courses

        result = []
        dept_map = {
            'cs': 'CSIE',      # Computer Science
            'math': 'MATH',    # Mathematics
            'general': 'GEN'   # General Education
        }
        prefix = dept_map.get(department, '')
        
        for c in courses:
            # Match based on course code prefix
            if prefix and c.code.upper().startswith(prefix):
                result.append(c)
            # Fallback: match based on category type for general ed
            elif department == 'general' and c.category_label() == '通識':
                result.append(c)
        
        return result


class CreditsFilter(FilterStrategy):
    """Filter courses by credit hours."""

    def apply(
        self, courses: list[BaseCourse], context: SearchContext
    ) -> list[BaseCourse]:
        """Filter by exact credit count."""
        credits = context.extras.get("credits")
        if credits is None:
            return courses

        target_credits = int(credits) if isinstance(credits, str) else credits
        result = []
        for c in courses:
            if c.get_credits() == target_credits:
                result.append(c)
        return result


class NLQueryCommand(FilterStrategy):
    """Pass"""
