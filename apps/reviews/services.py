"""ORM ↔ domain wiring for Group E views (UC-11 / UC-12 / UC-13).

The domain ``CourseRating`` and ``StructuredReview`` classes are
Django-free per the import-linter contract. This module supplies the
``persister`` callables that translate validated domain objects into
``ReviewRecord`` rows and back.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from apps.core.models import CourseRecord
from apps.core.services import course_record_to_domain, teacher_record_to_domain
from apps.reviews.models import GradeDistributionRecord, ReviewRecord
from domain.core.student import Student
from domain.reviews.course_rating import CourseRating
from domain.reviews.structured_review import SECTION_LABELS, StructuredReview

if TYPE_CHECKING:
    pass


def _orm_persister_factory(course_record: CourseRecord):
    """Return a callable that writes a CourseRating or StructuredReview row.

    Bundles the FK lookup so a single course can be re-used across many
    saves without re-querying ``CourseRecord``.
    """

    def _persist(review: CourseRating | StructuredReview) -> None:
        if isinstance(review, StructuredReview):
            assert review.rating is not None
            rating = review.rating
            sections_payload = dict(review.sections)
            body = review.sections.get("verdict", "")
        else:
            rating = review
            sections_payload = {}
            body = review.body

        ReviewRecord.objects.create(
            course=course_record,
            semester=rating.semester,
            rating=rating.rating,
            body=body,
            teaching_quality=rating.teaching_quality,
            content_depth=rating.content_depth,
            workload=rating.workload,
            grading_sweetness=rating.grading_sweetness,
            sections=sections_payload,
            is_anonymous=True,
        )

    return _persist


def submit_course_rating(
    *,
    course_record: CourseRecord,
    author: Student,
    semester: str,
    teaching_quality: int,
    content_depth: int,
    workload: int,
    grading_sweetness: int,
    body: str = "",
) -> CourseRating:
    """Build a CourseRating, validate it, and persist it to ReviewRecord.

    Raises ``ValueError`` from ``CourseRating.validate`` if the inputs are
    out of range. On success, returns the validated domain object so the
    view can echo a confirmation back to the user.
    """
    course = course_record_to_domain(course_record)
    rating = CourseRating(
        course=course,
        author=author,
        teaching_quality=teaching_quality,
        content_depth=content_depth,
        workload=workload,
        grading_sweetness=grading_sweetness,
        semester=semester,
        body=body,
        persister=_orm_persister_factory(course_record),
    )
    rating.publish()
    return rating


def submit_structured_review(
    *,
    course_record: CourseRecord,
    author: Student,
    semester: str,
    teaching_quality: int,
    content_depth: int,
    workload: int,
    grading_sweetness: int,
    sections: dict[str, str],
) -> StructuredReview:
    """Build a StructuredReview, validate it, persist it as ReviewRecord."""
    course = course_record_to_domain(course_record)
    inner_rating = CourseRating(
        course=course,
        author=author,
        teaching_quality=teaching_quality,
        content_depth=content_depth,
        workload=workload,
        grading_sweetness=grading_sweetness,
        semester=semester,
    )
    structured = StructuredReview(
        course=course,
        author=author,
        rating=inner_rating,
        sections=sections,
        semester=semester,
        persister=_orm_persister_factory(course_record),
    )
    structured.publish()
    return structured


# ---------------------------------------------------------------------------
# Read-side helpers — used by ReviewsFeedView / CourseDetailView
# ---------------------------------------------------------------------------


def aggregate_ratings(review_records: Iterable[ReviewRecord]) -> dict:
    """Return per-dim averages + overall + sample size for a course's reviews.

    Returns zeros (with sample_size = 0) when the iterable is empty so the
    caller can render '— / 5' without special-casing the no-reviews case.
    """
    rows = list(review_records)
    n = len(rows)
    if n == 0:
        return {
            "teaching_quality": 0.0,
            "content_depth": 0.0,
            "workload": 0.0,
            "grading_sweetness": 0.0,
            "overall": 0.0,
            "sample_size": 0,
        }
    teach = sum(r.teaching_quality for r in rows) / n
    content = sum(r.content_depth for r in rows) / n
    workload = sum(r.workload for r in rows) / n
    grading = sum(r.grading_sweetness for r in rows) / n
    return {
        "teaching_quality": round(teach, 2),
        "content_depth": round(content, 2),
        "workload": round(workload, 2),
        "grading_sweetness": round(grading, 2),
        "overall": round((teach + content + grading) / 3, 2),  # workload reverse-scored
        "sample_size": n,
    }


def structured_sections(review_record: ReviewRecord) -> dict[str, str]:
    """Return a fully-populated 6-key dict from a record's sections JSON.

    Falls back to ``{label: ""}`` for missing labels so the template can
    safely iterate ``SECTION_LABELS`` without ``|default``.
    """
    raw = review_record.sections or {}
    return {label: raw.get(label, "") for label in SECTION_LABELS}


def grade_distribution_for(course_record: CourseRecord) -> list[dict]:
    """Return per-year grade rows ordered newest-first for UC-12 rendering."""
    return [
        {
            "year": gr.year,
            "a_plus_rate": gr.a_plus_rate,
            "a_rate": gr.a_rate,
            "b_rate": gr.b_rate,
            "c_or_lower_rate": gr.c_or_lower_rate,
            "a_plus_pct": int(round(gr.a_plus_rate * 100)),
        }
        for gr in (
            GradeDistributionRecord.objects
            .filter(course=course_record)
            .order_by("-year")
        )
    ]


def teacher_full_label(course_record: CourseRecord) -> str:
    """``張教授`` / ``林副教授`` etc. Convenience for templates."""
    teacher = teacher_record_to_domain(course_record.teacher)
    return f"{teacher.name} {teacher.title}".strip()
