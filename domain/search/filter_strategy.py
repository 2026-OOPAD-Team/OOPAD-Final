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
        """Filter by exact credit count.

        ``credits`` reaches us straight off the ``/search/`` query string
        (SearchView appends this strategy for any non-empty value), so a
        hand-edited ``?credits=abc`` must degrade to "no credit filter"
        rather than raise — same contract as PeriodRangeFilter /
        PeriodStartFilter / MinRatingFilter above.
        """
        credits = context.extras.get("credits")
        if credits is None:
            return courses

        try:
            target_credits = int(credits)
        except (TypeError, ValueError):
            return courses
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

    Legacy path: uses :class:`MLService` (KeyBERT). The newer hybrid
    pipeline goes through :class:`NLQueryDispatcher` and writes its
    :class:`ParsedQuery` into ``context.extras`` directly at the view
    layer; this strategy stays for back-compat with the
    ``DJANGO_ENABLE_ML_SEARCH`` path.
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


class DayFilter(FilterStrategy):
    """Keep courses whose any timeslot.day appears in ``extras['days']``.

    ``days`` is a tuple of 1..7 weekday integers. An empty / missing
    value passes every course through (no filter applied).
    """

    def apply(
        self, courses: list[BaseCourse], context: SearchContext,
    ) -> list[BaseCourse]:
        days_raw = context.extras.get("days") or ()
        if not days_raw:
            return courses
        days = frozenset(days_raw)
        return [
            c for c in courses
            if any(slot.day in days for slot in c.timeslots)
        ]


class PeriodRangeFilter(FilterStrategy):
    """Keep courses with any timeslot in ``extras['period_range']`` (lo..hi)."""

    def apply(
        self, courses: list[BaseCourse], context: SearchContext,
    ) -> list[BaseCourse]:
        rng = context.extras.get("period_range")
        if not rng:
            return courses
        try:
            lo, hi = rng
            lo = int(lo)
            hi = int(hi)
        except (TypeError, ValueError):
            return courses
        return [
            c for c in courses
            if any(lo <= slot.period <= hi for slot in c.timeslots)
        ]


class FreeDayFilter(FilterStrategy):
    """Drop courses that have any timeslot on the requested free days.

    ``extras['free_days']`` is a tuple of 1..7 weekday integers the
    student wants to leave open. Any course that lands on one of those
    days is excluded. Missing / empty value passes everything through.

    Example: ``free_days=(3,)`` → "週三沒課的課" — keep only courses
    that do NOT meet on Wednesday.
    """

    def apply(
        self, courses: list[BaseCourse], context: SearchContext,
    ) -> list[BaseCourse]:
        free_raw = context.extras.get("free_days") or ()
        if not free_raw:
            return courses
        free = frozenset(free_raw)
        return [
            c for c in courses
            if not any(slot.day in free for slot in c.timeslots)
        ]


class PeriodStartFilter(FilterStrategy):
    """Keep courses with at least one timeslot at ``extras['period_start']``.

    Used when the student named a specific period number ("週一第一節").
    A missing value passes through. Note this is independent of
    ``PeriodRangeFilter`` — they can both apply (period_start is a
    point check; period_range is a window check).
    """

    def apply(
        self, courses: list[BaseCourse], context: SearchContext,
    ) -> list[BaseCourse]:
        target = context.extras.get("period_start")
        if target is None:
            return courses
        try:
            target_int = int(target)
        except (TypeError, ValueError):
            return courses
        return [
            c for c in courses
            if any(slot.period == target_int for slot in c.timeslots)
        ]


class InstructorFilter(FilterStrategy):
    """Keep courses whose teacher name matches ``extras['instructor']``.

    Multi-character needles use substring match so "林軒田" matches
    "林軒田" and also "林軒田老師" stored in the catalog. A single CJK
    character is a SURNAME reference (「紀老師」 means 姓紀), so it must
    prefix-match — plain substring also matched 李紀舍 / 林學紀 and
    flooded the result list. Missing value passes through.
    """

    def apply(
        self, courses: list[BaseCourse], context: SearchContext,
    ) -> list[BaseCourse]:
        target = context.extras.get("instructor")
        if not target:
            return courses
        needle = str(target).strip()
        if not needle:
            return courses
        result: list[BaseCourse] = []
        for c in courses:
            teacher_name = (c.teacher.name if c.teacher else "") or ""
            if len(needle) == 1:
                matched = teacher_name.startswith(needle)
            else:
                matched = needle in teacher_name
            if matched:
                result.append(c)
        return result


class SubjectKeywordFilter(FilterStrategy):
    """Keep courses whose name contains any of ``extras['subject_keywords']``.

    These are canonical substrings ("線性代數") expanded by the parser
    from a student alias ("線代"). OR-semantics: a course passes if it
    matches any of the listed substrings. Missing / empty value passes
    everything through.
    """

    def apply(
        self, courses: list[BaseCourse], context: SearchContext,
    ) -> list[BaseCourse]:
        targets = context.extras.get("subject_keywords") or ()
        if not targets:
            return courses
        needles = [str(t).strip() for t in targets if str(t).strip()]
        if not needles:
            return courses
        result: list[BaseCourse] = []
        for c in courses:
            name = (c.name or "")
            if any(n in name for n in needles):
                result.append(c)
        return result


class MinRatingFilter(FilterStrategy):
    """Inclusive-on-zero variant of :class:`RatingFilter` for the NL path.

    Mirrors ``apps.courses.views._filter_by_rating_inclusive``: a
    course with ``get_avg_rating() == 0`` is treated as "unrated" and
    kept, since the live catalog has very few reviews and a strict
    ``>=`` cutoff would empty the result set. Rated courses must clear
    the threshold.
    """

    def apply(
        self, courses: list[BaseCourse], context: SearchContext,
    ) -> list[BaseCourse]:
        min_rating = context.extras.get("min_rating")
        if min_rating is None:
            return courses
        try:
            threshold = float(min_rating)
        except (TypeError, ValueError):
            return courses
        result: list[BaseCourse] = []
        for c in courses:
            rating = c.get_avg_rating() or 0.0
            if rating == 0.0 or rating >= threshold:
                result.append(c)
        return result


class GradingSweetnessFilter(FilterStrategy):
    """Keep courses whose A+ rate suggests at least the requested sweetness.

    We don't have a first-class "grading sweetness" field yet — the
    closest proxy is the historical A+ percentage from
    ``GradeDistRecord``. The conversion is ``sweetness = a_plus_pct /
    20`` (so 100% A+ ≈ 5.0 "very sweet").

    Inclusive on unrated courses: a course with no grade history
    (``a_plus_pct == 0``) is treated as "unknown" and kept, mirroring
    the same convention as :func:`_filter_by_rating_inclusive` in the
    view layer. Without this, every course in the live catalog would be
    filtered out because GradeDistRecord is sparsely populated.

    TODO: wire to a real ReviewRecord aggregation once the grading-sweetness
    dimension is added to the review model.
    """

    def apply(
        self, courses: list[BaseCourse], context: SearchContext,
    ) -> list[BaseCourse]:
        min_sw = context.extras.get("grading_sweetness_min")
        if min_sw is None:
            return courses
        try:
            threshold = float(min_sw)
        except (TypeError, ValueError):
            return courses

        result: list[BaseCourse] = []
        for c in courses:
            grade_dist = c.get_grade_dist()
            a_plus_pct = 0.0
            if hasattr(grade_dist, "a_plus_pct") and grade_dist.a_plus_pct is not None:
                try:
                    a_plus_pct = float(grade_dist.a_plus_pct)
                except (TypeError, ValueError):
                    a_plus_pct = 0.0
            elif isinstance(grade_dist, dict) and "A+" in grade_dist:
                try:
                    a_plus_pct = float(grade_dist["A+"])
                except (TypeError, ValueError):
                    a_plus_pct = 0.0
            sweetness = a_plus_pct / 20.0
            # Unrated courses ride through; rated courses must meet threshold.
            if a_plus_pct == 0.0 or sweetness >= threshold:
                result.append(c)
        return result
