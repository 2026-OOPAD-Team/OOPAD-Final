"""ORM ↔ domain wiring for Group E views (UC-11 / UC-12 / UC-13).

The domain ``CourseRating`` and ``StructuredReview`` classes are
Django-free per the import-linter contract. This module supplies the
``persister`` callables that translate validated domain objects into
``ReviewRecord`` rows and back.
"""
from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import TYPE_CHECKING

from django.utils import timezone

from apps.core.models import CourseRecord, StudentRecord
from apps.core.services import course_record_to_domain, teacher_record_to_domain
from apps.reviews.models import GradeDistributionRecord, ReviewRecord
from domain.core.student import Student
from domain.reviews.course_rating import CourseRating
from domain.reviews.structured_review import SECTION_LABELS, StructuredReview

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


def _today_label() -> str:
    """Render today the way the rest of the app renders dates.

    ``ReviewRecord`` carries no timestamp column, only the free-text
    ``created_label`` the course detail page prints next to a review.
    Stamping it on every write is what keeps a rewritten review from
    still advertising the date of its first draft. Format follows
    ``apps.core.views._notification_time_label`` (``M 月 D 日``), with the
    year in front because a review outlives the term it describes.
    """
    today = timezone.localdate()
    return f"{today.year} 年 {today.month} 月 {today.day} 日"


def _orm_persister_factory(
    course_record: CourseRecord,
    *,
    author_record: StudentRecord | None = None,
    is_anonymous: bool = True,
):
    """Return a callable that writes a CourseRating or StructuredReview row.

    Bundles the FK lookups so a single course / author can be re-used
    across many saves without re-querying. ``author_record`` lands on
    ``ReviewRecord.author``; pass ``None`` to keep the legacy fixture
    behaviour of an unattributed row.

    One author gets one review per course: a repeat submission overwrites
    the row they already have instead of appending another, semester field
    included. The form has no edit path, so an unconditional create turned
    every extra click (or browser back-and-resubmit) into a permanent
    duplicate that inflated the course's ``sample_size`` / ``review_count``
    — the latter being the reviews feed's primary sort key.

    The key is deliberately (course, author) and not (course, author,
    semester). ``semester`` is free text from the POST body, checked only
    against a format regex, and nothing verifies the author ever took the
    course, so folding it into the key handed one student ~3000 distinct
    "reviews" per course just by retyping the box. Retaking a course is
    rare enough that updating the single review is the right trade.
    Enforced here rather than with a DB unique constraint because
    production already holds duplicate rows that need a dedup migration
    first.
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

        payload = {
            # ``semester`` is part of the payload, not the lookup: a
            # rewrite that also corrects the term must move the stored
            # value instead of forking a second review.
            "semester": rating.semester,
            "rating": rating.rating,
            "body": body,
            "teaching_quality": rating.teaching_quality,
            "content_depth": rating.content_depth,
            "workload": rating.workload,
            "grading_sweetness": rating.grading_sweetness,
            "sections": sections_payload,
            "is_anonymous": is_anonymous,
            # Stamped on create *and* update so a review rewritten months
            # later stops showing the date of its first draft.
            "created_label": _today_label(),
        }

        existing = None
        if author_record is not None:
            # ``.first()`` on a newest-first ordering rather than ``.get()``:
            # rows written before this guard existed can already be
            # duplicated, and MultipleObjectsReturned would 500 the form.
            existing = (
                ReviewRecord.objects
                .filter(course=course_record, author=author_record)
                .order_by("-id")
                .first()
            )

        if existing is None:
            ReviewRecord.objects.create(
                course=course_record,
                author=author_record,
                **payload,
            )
            return

        # ``helpful`` and ``is_hidden`` are deliberately left alone: votes
        # belong to the review slot, and a moderator's take-down must not
        # be undone by the author re-submitting.
        for name, value in payload.items():
            setattr(existing, name, value)
        existing.save(update_fields=list(payload))
        logger.info(
            "review updated in place course=%s author=%s semester=%s review=%s",
            course_record.code,
            author_record.student_id,
            rating.semester,
            existing.pk,
        )

    return _persist


def submit_course_rating(
    *,
    course_record: CourseRecord,
    author: Student,
    author_record: StudentRecord | None = None,
    semester: str,
    teaching_quality: int,
    content_depth: int,
    workload: int,
    grading_sweetness: int,
    body: str = "",
    is_anonymous: bool = True,
) -> CourseRating:
    """Build a CourseRating, validate it, and persist it to ReviewRecord.

    Raises ``ValueError`` from ``CourseRating.validate`` if the inputs are
    out of range. On success, returns the validated domain object so the
    view can echo a confirmation back to the user. ``author_record`` is
    written to ``ReviewRecord.author`` — pass it whenever the caller has
    the ORM row, so anonymous spam is auditable post-hoc.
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
        persister=_orm_persister_factory(
            course_record,
            author_record=author_record,
            is_anonymous=is_anonymous,
        ),
    )
    rating.publish()
    return rating


def submit_structured_review(
    *,
    course_record: CourseRecord,
    author: Student,
    author_record: StudentRecord | None = None,
    semester: str,
    teaching_quality: int,
    content_depth: int,
    workload: int,
    grading_sweetness: int,
    sections: dict[str, str],
    is_anonymous: bool = True,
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
        persister=_orm_persister_factory(
            course_record,
            author_record=author_record,
            is_anonymous=is_anonymous,
        ),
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
    # ``overall`` is the mean of the explicit ``rating`` field the reviewer
    # gave — the same basis the reviews feed card and its sort use
    # (ReviewsFeedView avg_rating). Previously this synthesised an overall
    # from (teach+content+grading)/3, which silently disagreed with the
    # feed headline by ~0.5 for the same course. Keep one canonical number.
    overall = sum(r.rating for r in rows) / n
    return {
        "teaching_quality": round(teach, 2),
        "content_depth": round(content, 2),
        "workload": round(workload, 2),
        "grading_sweetness": round(grading, 2),
        "overall": round(overall, 1),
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
