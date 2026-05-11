"""FilterStrategy — Strategy Pattern for course filtering.

Owner: 呂益鈞 (Group A, UC-1, UC-2)

Concrete strategies in this module:
  - ConflictFilter        (UC-1: 不衝堂篩選)
  - TimeSlotGridFilter    (UC-1: 時段格子點選)
  - RatingFilter          (filter by avg rating >= N)
  - GradeDistFilter       (filter by A+ rate >= N%)
  - DepartmentFilter      (filter by department code prefix)
  - CreditsFilter         (filter by exact credit hours)

UC-2 自然語言搜尋 (NL query → strategy chain) lives in a separate module
once UC-2 is implemented.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .mlservice import MLService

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
    """
    UC-1 & UC-2: Unified Time Filter.
    Handles manual grid clicks and AI-extracted ranges (e.g., Friday Afternoon).
    """
    def apply(self, courses: list[BaseCourse], context: SearchContext) -> list[BaseCourse]:
        # 1. Safely retrieve parameters from the Adapter (MLService)
        target_day = context.extras.get("day")
        target_periods = context.extras.get("periods")
        # Support UC-1 manual grid selection if present
        selected_slots = context.extras.get('selected_slots', [])

        # If no time filters are provided, return all courses
        if target_day is None and not selected_slots:
            return courses

        filtered_results = []
        for course in courses:
            # Check for UC-2 AI extracted criteria
            if target_day is not None:
                # Normalize periods into a list for consistent 'in' checking
                if isinstance(target_periods, (list, tuple)):
                    check_periods = target_periods
                else:
                    check_periods = [target_periods]

                # A course matches if ANY of its slots match the requested day and period
                match = any(
                    slot.day == target_day and (not target_periods or slot.period in check_periods)
                    for slot in course.timeslots
                )
                if match:
                    filtered_results.append(course)
                    continue # Move to next course once a match is found

            # Check for UC-1 Manual Grid selection (e.g., [{'d': 1, 'p': 1}])
            if selected_slots:
                course_slots = {(s.day, s.period) for s in course.timeslots}

                # FIX: Handle objects (from SearchView) vs Dicts (from potential API/ML)
                selected_set = set()
                for s in selected_slots:
                    if hasattr(s, 'day'): # It's a TimeSlot object
                        selected_set.add((s.day, s.period))
                    elif isinstance(s, dict): # It's a dictionary
                        selected_set.add((s.get('d'), s.get('p')))

                if course_slots & selected_set:
                    filtered_results.append(course)

        return filtered_results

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
                    val = grade_dist.a_plus_pct
                    a_plus_pct = float(val) if val is not None else 0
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
            # Match based on course code prefix or general ed category
            if (prefix and c.code.upper().startswith(prefix)) or (
                department == 'general' and c.category_label() == '通識'
            ):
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


class CategoryFilter(FilterStrategy):
    """
    UC-1 & UC-2 Category Filtering.
    Filters courses based on whether they are Required, Elective, or General Education.
    """
    def apply(self, courses: list[BaseCourse], context: SearchContext) -> list[BaseCourse]:
        # Safely retrieve the extracted category (required, elective, or general)
        category = context.extras.get("category")

        # If no category is requested, pass through all courses
        if not category:
            return courses

        target = category.lower()
        result = []

        # Inside CategoryFilter.apply
        for c in courses:
        # 1. Extract domain properties into clear variables
            is_req = c.category_label()=='必修'
            is_gen_ed = (c.category_label() == '通識')

            # 2. Define match conditions (keeps logic readable and short)
            match_gen = (target == 'general' and is_gen_ed)
            match_req = (target == 'required' and is_req)
            match_elec = (target == 'elective' and not is_req and not is_gen_ed)

            # 3. Apply the simplified check
            if match_gen or match_req or match_elec:
                result.append(c)

        return result


class NLQueryCommand(FilterStrategy):
    def apply(self, courses, context):
        query = context.extras.get('query_string')
        if query:
            # Delegate heavy lifting to MLService [cite: 596, 628]
            extracted = MLService.extract_params(query)
            context.extras.update(extracted)
        print(f'After nlq the lenth of course is still {len(courses)}')
        print(f'Context after NLQ : {context}')
        return courses
