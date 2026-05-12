"""StructuredReview — UC-13 6-section NTU-Rating-style review.

Owner: 黃以謙

A long-form review broken into six labelled sections so the reader can
scan the parts that matter to them without reading the whole wall of
text:

  - content   授課內容
  - teaching  教學方式
  - material  教材
  - homework  作業考試
  - grade     評分佔比
  - verdict   總評

A StructuredReview composes a CourseRating internally — the structured
prose is *paired* with a numeric rubric, so the same row in the DB can
back both UC-11 (numeric) and UC-13 (structured) consumers.

Persistence is decoupled the same way as CourseRating: callers inject a
``persister`` callable so the domain stays Django-free.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from domain.reviews.base_review import BaseReview
from domain.reviews.course_rating import CourseRating

SECTION_LABELS = (
    "content",
    "teaching",
    "material",
    "homework",
    "grade",
    "verdict",
)

# How long a section can be before we consider the review spam-y. The
# numbers are deliberately generous: a thoughtful "verdict" section often
# runs ~500 chars and we shouldn't bounce that.
_MIN_VERDICT_CHARS = 20
_MAX_SECTION_CHARS = 2000


@dataclass
class StructuredReview(BaseReview):
    """6-section structured review of a course (UC-13)."""

    rating: CourseRating | None = None
    sections: dict[str, str] = field(default_factory=dict)
    semester: str = ""

    persister: Callable[[StructuredReview], None] | None = field(
        default=None, repr=False, compare=False,
    )

    def validate(self) -> None:
        """Validate the six labelled sections and the embedded rating."""
        if self.rating is None:
            raise ValueError(
                "StructuredReview requires an embedded CourseRating "
                "(structured prose must come with a numeric rubric)."
            )
        if not self.semester:
            raise ValueError("semester is required (e.g. '113-1')")
        if self.rating.semester and self.rating.semester != self.semester:
            raise ValueError(
                "embedded rating.semester must match this review's semester"
            )

        unknown = set(self.sections) - set(SECTION_LABELS)
        if unknown:
            raise ValueError(
                f"unknown section label(s): {sorted(unknown)}. "
                f"Allowed: {list(SECTION_LABELS)}"
            )

        # Six explicit sections; missing keys count as empty.
        normalised: dict[str, str] = {}
        for label in SECTION_LABELS:
            value = (self.sections.get(label) or "").strip()
            if len(value) > _MAX_SECTION_CHARS:
                raise ValueError(
                    f"section {label!r} too long ({len(value)} chars; "
                    f"max {_MAX_SECTION_CHARS})"
                )
            normalised[label] = value
        self.sections = normalised

        # The "verdict" section is the headline summary — require some
        # substance so reviews aren't just rubrics in disguise.
        if len(self.sections["verdict"]) < _MIN_VERDICT_CHARS:
            raise ValueError(
                f"verdict section must be at least {_MIN_VERDICT_CHARS} chars "
                "(this is the headline summary readers scan first)"
            )

        # Propagate semester onto the embedded rating, then validate it.
        # This keeps the two halves of a structured review in sync without
        # forcing callers to set semester twice.
        if not self.rating.semester:
            self.rating.semester = self.semester
        self.rating.validate()

    def _persist(self) -> None:
        if self.persister is None:
            raise NotImplementedError(
                "StructuredReview has no persister; "
                "callers must inject one (see apps.reviews.services).",
            )
        self.persister(self)
