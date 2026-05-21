"""TeacherPortal — UC-18 / UC-20 teacher-side dashboard aggregate.

Read-only facade for teacher analytics:
- list_my_courses: get the teacher's courses
- get_course_review_statistics: 4-dimension averages
- list_anonymous_review_comments: filter anonymous review comments
- get_grade_trend: yearly grade-distribution trend

Write operations (course CRUD) live in apps/teacher/views.py operating on
CourseRecord directly. Cross-group notification (UC-19) goes through
SyllabusUpdate (Subject) — TeacherPortal does NOT publish events.

Owner: 周星瑀 (Group H)
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.core.teacher import Teacher


class TeacherPortal:
    """Read-only aggregate root for a teacher's dashboard.

    Args:
        teacher: The owning Teacher (optional — analytics methods don't need it).
        courses: Pre-loaded list of BaseCourse the teacher owns. Defaults to empty.
    """

    def __init__(
        self,
        teacher: Teacher | None = None,
        courses: list[BaseCourse] | None = None,
    ) -> None:
        self.teacher = teacher
        self._courses: list[BaseCourse] = courses or []

    def list_my_courses(self) -> list[BaseCourse]:
        """Return courses owned by this teacher (UC-18 / UC-20)."""
        return list(self._courses)

    def get_course_review_statistics(self, reviews: list[object]) -> dict[str, float]:
        """UC-20. Calculate four-dimension review statistics (rounded to 2 decimals)."""
        dimensions = [
            "teaching_quality",
            "content_depth",
            "workload",
            "grading_sweetness",
        ]

        if not reviews:
            return dict.fromkeys(dimensions, 0.0)

        totals = dict.fromkeys(dimensions, 0.0)

        for review in reviews:
            for dimension in dimensions:
                score = getattr(review, dimension)
                # ReviewRecord defaults dimension scores to 0 and
                # ``CourseRating.validate`` accepts 0..5 (a brand-new
                # plain UC-11 review has no per-dimension ratings yet,
                # so they sit at 0). Reject only values outside that
                # band — the previous ``< 1`` lower bound 500'd any
                # teacher dashboard that included a "no-detail" review.
                if score < 0 or score > 5:
                    raise ValueError("review score must be between 0 and 5")
                totals[dimension] += score

        return {
            dimension: round(totals[dimension] / len(reviews), 2)
            for dimension in dimensions
        }

    def list_anonymous_review_comments(self, reviews: list[object]) -> list[str]:
        """UC-20. Return anonymous non-empty review comments."""
        comments: list[str] = []
        for review in reviews:
            comment = getattr(review, "comment", "")
            is_anonymous = getattr(review, "is_anonymous", False)
            if is_anonymous and comment:
                comments.append(comment)
        return comments

    def get_grade_trend(self, records: list[object]) -> list[dict[str, float | str]]:
        """UC-20. Return yearly grade distribution trend.

        Multiple ``GradeDistributionRecord`` rows may exist for a single
        ``year`` (a teacher who teaches two courses in the same term has
        one row per course). To keep the trend chart one-data-point-per-
        term, rows sharing the same ``year`` are aggregated by averaging
        their rates. If a record carries an ``enrolled_count`` attribute
        it is used as the weight; otherwise each row contributes equally.

        Results are returned sorted by ``year`` ascending.

        Raises:
            ValueError: if any record's rates don't sum to 1.0.
        """
        # Bucket rows by year, validate each row, and remember the weight.
        buckets: dict[str, list[tuple[object, float]]] = {}
        for record in records:
            total = (
                record.a_plus_rate
                + record.a_rate
                + record.b_rate
                + record.c_or_lower_rate
            )
            if round(total, 2) != 1.0:
                raise ValueError("grade distribution rates must sum to 1.0")
            weight = float(getattr(record, "enrolled_count", 0) or 0)
            buckets.setdefault(record.year, []).append((record, weight))

        trend: list[dict[str, float | str]] = []
        for year in sorted(buckets):
            entries = buckets[year]
            total_weight = sum(weight for _, weight in entries)
            use_weighted = total_weight > 0
            divisor = total_weight if use_weighted else float(len(entries))

            def _mean(
                attr: str,
                entries=entries,
                divisor=divisor,
                use_weighted=use_weighted,
            ) -> float:
                if use_weighted:
                    return sum(getattr(r, attr) * w for r, w in entries) / divisor
                return sum(getattr(r, attr) for r, _ in entries) / divisor

            trend.append({
                "year": year,
                "a_plus_rate": _mean("a_plus_rate"),
                "a_rate": _mean("a_rate"),
                "b_rate": _mean("b_rate"),
                "c_or_lower_rate": _mean("c_or_lower_rate"),
            })
        return trend
