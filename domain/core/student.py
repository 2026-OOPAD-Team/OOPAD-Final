"""Student — the central actor.

Holds enrolled courses, planned timetable versions, identity profiles
(major / double-major / minor / program), and authored reviews.

This module only defines the Student aggregate root; the lists it holds
reference types from other domain modules — those are forward-typed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse

    # Forward references — concrete types live in other groups.
    from domain.graduation.identity_profile import IdentityProfile
    from domain.planner.timetable_version import TimetableVersion
    from domain.reviews.base_review import BaseReview


@dataclass
class Student:
    """A university student, the central actor.

    Args:
        student_id: NTNU student ID (e.g. "41143203s").
        name: Display name.
        department: Department code.
        grade: Year of study (1-4 for undergrad, 5+ for delayed graduation).
    """

    student_id: str
    name: str
    department: str
    grade: int
    enrolled_courses: list[BaseCourse] = field(default_factory=list)
    planned_versions: list[TimetableVersion] = field(default_factory=list)
    identity_profiles: list[IdentityProfile] = field(default_factory=list)
    authored_reviews: list[BaseReview] = field(default_factory=list)

    def enroll(self, course: BaseCourse) -> None:
        """Add ``course`` to enrolled list (idempotent)."""
        if course not in self.enrolled_courses:
            self.enrolled_courses.append(course)

    def drop(self, course: BaseCourse) -> None:
        """Remove ``course`` from enrolled list (no-op if not enrolled)."""
        if course in self.enrolled_courses:
            self.enrolled_courses.remove(course)

    @property
    def total_credits(self) -> int:
        """Sum of credits across enrolled courses."""
        return sum(c.get_credits() for c in self.enrolled_courses)
