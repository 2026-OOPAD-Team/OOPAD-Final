"""UC-12 grade distribution value object.

A frozen dataclass that captures one semester's grade distribution for
a course (A+ / A / B / C-or-below rates as fractions in [0, 1]) and
exposes the small set of derivations used by the reviews UI:

- ``above_a_rate()``       : combined A+/A rate, useful for "is this
                              course grade-friendly?" heuristics.
- ``is_grade_friendly()``  : boolean threshold check on ``above_a_rate``.
- ``to_chart_dict()``      : presentation-shaped dict of integer
                              percentages keyed by display labels,
                              ready to be JSON-serialized for the
                              front-end bar chart.

Construct from the ORM row via ``GradeDistribution.from_row(row)`` when
hydrating from ``apps.reviews.services.grade_distribution_for``.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class GradeDistribution:
    """Immutable value object for one (course, year) grade row."""

    year: str
    a_plus_rate: float
    a_rate: float
    b_rate: float
    c_or_lower_rate: float

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> GradeDistribution:
        """Build a GradeDistribution from the dict shape used by services.

        Accepts the rows produced by ``grade_distribution_for`` so the
        view layer never has to know the field names twice.
        """
        return cls(
            year=str(row["year"]),
            a_plus_rate=float(row["a_plus_rate"]),
            a_rate=float(row["a_rate"]),
            b_rate=float(row["b_rate"]),
            c_or_lower_rate=float(row["c_or_lower_rate"]),
        )

    def above_a_rate(self) -> float:
        """Combined A+ and A rate, in [0, 1]."""
        return self.a_plus_rate + self.a_rate

    def is_grade_friendly(self, threshold: float = 0.40) -> bool:
        """Whether the combined A+/A rate meets the friendliness threshold.

        Uses ``>=`` so a course exactly at the threshold counts as
        friendly — the threshold is a minimum acceptable bar, not a
        strict above-the-bar gate.
        """
        return self.above_a_rate() >= threshold

    def to_chart_dict(self) -> dict[str, int]:
        """Presentation-shaped dict of integer percentages.

        Keys match the bar-chart labels rendered by ``course_detail``;
        values are rounded to whole percentage points so the JSON
        payload stays compact and the chart renders crisply.
        """
        return {
            "A+": round(self.a_plus_rate * 100),
            "A": round(self.a_rate * 100),
            "B": round(self.b_rate * 100),
            "C以下": round(self.c_or_lower_rate * 100),
        }
