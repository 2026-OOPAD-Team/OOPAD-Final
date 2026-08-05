"""CourseRating — UC-11 concrete 4-dim numeric review.

Owner: 黃以謙

Each review is a 4-dimensional rubric on a 0–5 integer scale:
  - teaching_quality (授課)
  - content_depth     (內容)
  - workload          (負擔, lower = lighter)
  - grading_sweetness (給分, higher = more A+)

The overall ``rating`` field is the average across all four dimensions
(rounded half-up to the nearest integer), computed by ``validate`` so
the persistence layer always sees a consistent value.

Persistence is decoupled from this class: callers inject a ``persister``
callable (typically a service that writes to ``apps.reviews.ReviewRecord``)
so the domain stays Django-free per the import-linter contract.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from domain.reviews.base_review import BaseReview

_VALID_RANGE = range(0, 6)  # 0–5 inclusive
_FOUR_DIM_LABELS = ("teaching_quality", "content_depth", "workload", "grading_sweetness")

# ROC ``<3-digit year>-<term>`` — the same convention every other
# semester field in the system uses (apps.core.semester.CODE,
# CourseOffering, RecordsView.SEMESTER_RE in the planner, which imports
# this very string so the two can never drift again). Pinning it here is
# not cosmetic: ``ReviewRecord.semester`` is CharField(16), so a
# free-form value such as "113學年度第一學期（大二上）" overflows the
# column and Postgres kills the whole INSERT, taking the four dimension
# scores and six prose sections down with it.
#
# ``[0-9]`` rather than ``\d``: ``\d`` is Unicode-aware, so "１１３-1"
# (full-width) and "١١٣-1" (Arabic-Indic) matched and were then stored
# as semesters that never compare equal to ``apps.core.semester.CODE``
# — and, on the reviews side, gave one author an unbounded supply of
# "different" semesters to spam a course with. ``\Z`` rather than ``$``
# for the same reason: ``$`` also matches just before a trailing
# newline, so "113-1\n" slipped through.
SEMESTER_PATTERN = r"\A[0-9]{3}-[1-3]\Z"
SEMESTER_RE = re.compile(SEMESTER_PATTERN)


@dataclass
class CourseRating(BaseReview):
    """A 4-dim numeric rating of a course (UC-11)."""

    teaching_quality: int = 0
    content_depth: int = 0
    workload: int = 0
    grading_sweetness: int = 0
    semester: str = ""
    body: str = ""  # optional free-form comment alongside the numeric rubric
    rating: int = 0  # derived from the four dims by validate()

    # Persistence is injected so the domain stays decoupled from the ORM.
    # The ``apps.reviews.services`` module wires a function that writes to
    # ReviewRecord; tests pass a mock collector instead.
    persister: Callable[[CourseRating], None] | None = field(
        default=None, repr=False, compare=False,
    )

    def validate(self) -> None:
        """Range-check each dimension and compute the derived overall rating."""
        for dim in _FOUR_DIM_LABELS:
            value = getattr(self, dim)
            if not isinstance(value, int) or value not in _VALID_RANGE:
                raise ValueError(
                    f"{dim} must be an int in 0..5, got {value!r}"
                )
        if not self.semester:
            raise ValueError("semester is required (e.g. '113-1')")
        if not SEMESTER_RE.match(self.semester):
            # Truncate the echo: the offending value is unbounded user
            # input and this message can end up in an HTTP response.
            raise ValueError(
                "semester must look like '113-1' (3-digit ROC year + term "
                f"1-3), got {self.semester[:24]!r}"
            )

        # Half-up rounding to keep the overall display intuitive: 4.5 → 5.
        total = (
            self.teaching_quality
            + self.content_depth
            + self.workload
            + self.grading_sweetness
        )
        # round half away from zero (matches the user's mental average).
        self.rating = (total + 2) // 4

    def _persist(self) -> None:
        """Hand the validated rating off to the injected persister."""
        if self.persister is None:
            raise NotImplementedError(
                "CourseRating has no persister; "
                "callers must inject one (see apps.reviews.services).",
            )
        self.persister(self)
