"""FilterStrategy — Strategy Pattern for course filtering.

Owner: 呂益鈞 (Group A, UC-1, UC-2)

Concrete strategies in this module:
  - ConflictFilter        (UC-1: 不衝堂篩選)
  - TimeSlotGridFilter    (UC-1 grid + UC-2 NL semantic ranges)
  - RatingFilter          (filter by avg rating >= N)
  - GradeDistFilter       (filter by A+ rate >= N%)
  - DepartmentFilter      (filter by department code prefix)
  - CreditsFilter         (filter by exact credit hours)
  - CategoryFilter        (UC-2: 必修 / 選修 / 通識)
  - NLQueryCommand        (UC-2: NL query → SearchContext.extras)

NLQueryCommand pulls MLService lazily so importing this module does not
trigger the heavy KeyBERT model load.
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
    """UC-1 grid + UC-2 NL semantic range — unified time filter.

    A course passes iff it satisfies *every* applicable criterion (intersection):
      - UC-2: at least one timeslot on the extracted ``day`` (and, if
        ``periods`` was extracted, also in those periods);
      - UC-1: at least one timeslot in the manually-selected ``selected_slots``.
    A criterion that was not provided is treated as "no constraint" and
    passes automatically, so the chain naturally collapses to "UC-1 only"
    or "UC-2 only" depending on which side the caller populated.
    """

    def apply(
        self, courses: list[BaseCourse], context: SearchContext,
    ) -> list[BaseCourse]:
        target_day = context.extras.get("day")
        target_periods = context.extras.get("periods")
        selected_slots = context.extras.get("selected_slots", [])

        if target_day is None and not selected_slots:
            return courses

        # Normalise UC-2 period spec into a frozenset for cheap "in" checks.
        if target_periods is None:
            check_periods: frozenset[int] | None = None
        elif isinstance(target_periods, (list, tuple, set, frozenset)):
            check_periods = frozenset(target_periods)
        else:
            check_periods = frozenset({target_periods})

        # Build UC-1 selected (day, period) pairs once.
        selected_pairs: set[tuple[int, int]] = set()
        for s in selected_slots:
            if hasattr(s, "day"):
                selected_pairs.add((s.day, s.period))
            elif isinstance(s, dict):
                selected_pairs.add((s.get("d"), s.get("p")))

        def matches_uc2(course: BaseCourse) -> bool:
            if target_day is None:
                return True
            return any(
                slot.day == target_day
                and (check_periods is None or slot.period in check_periods)
                for slot in course.timeslots
            )

        def matches_uc1(course: BaseCourse) -> bool:
            if not selected_pairs:
                return True
            return any(
                (slot.day, slot.period) in selected_pairs
                for slot in course.timeslots
            )

        return [c for c in courses if matches_uc1(c) and matches_uc2(c)]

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
    """UC-2: parse the raw NL query and merge extracted filters into context.

    This strategy does not itself filter ``courses`` — it primes
    ``context.extras`` so the downstream Strategy chain (TimeSlotGridFilter,
    CategoryFilter, DepartmentFilter, …) can do the actual filtering.

    MLService is imported lazily so the module's import cost stays low for
    callers that never run NL search.
    """

    def apply(
        self, courses: list[BaseCourse], context: SearchContext,
    ) -> list[BaseCourse]:
        query = context.extras.get("query_string")
        if query:
            from domain.search.mlservice import MLService  # noqa: PLC0415

            extracted = MLService.extract_params(query)
            context.extras.update(extracted)
        return courses
