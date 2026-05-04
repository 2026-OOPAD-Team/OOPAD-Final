"""SlotRecommender — UC-10 empty-slot course recommendation.

Owner: 黃以謙
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.core.student import Student
    from domain.core.timeslot import TimeSlot


class SlotRecommender:
    """Suggest courses to fill a student's empty slots.

    Args:
        course_catalog: Optional list of courses to filter and rank.
            If None (default), recommend() always returns an empty list.
    """

    def __init__(self, course_catalog: list[BaseCourse] | None = None) -> None:
        self._course_catalog = course_catalog

    def recommend(
        self, student: Student | None, empty_slots: list[TimeSlot]
    ) -> list[BaseCourse]:
        """Return courses whose timeslots overlap any of the given empty slots.

        Courses are sorted by get_avg_rating() descending.  No GraduationTracker
        dependency — filtering is purely based on slot overlap and rating.

        Args:
            student: The student requesting recommendations (reserved for future
                identity-aware filtering; currently unused).
            empty_slots: List of TimeSlots the student has free.

        Returns:
            Filtered and sorted list of BaseCourse objects, or [] if no catalog.

        Owner: 黃以謙
        """
        if self._course_catalog is None:
            return []

        matches = [
            course
            for course in self._course_catalog
            if any(
                course_slot.overlaps(empty_slot)
                for course_slot in course.timeslots
                for empty_slot in empty_slots
            )
        ]
        return sorted(matches, key=lambda c: c.get_avg_rating(), reverse=True)
