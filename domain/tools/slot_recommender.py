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
    """Suggest courses to fill a student's empty slots."""

    def recommend(
        self, student: Student | None, empty_slots: list[TimeSlot]
    ) -> list[BaseCourse]:
        """Rank candidates by graduation urgency x course rating.

        Owner: 黃以謙
        """
        raise NotImplementedError("UC-10 待 黃以謙 實作")
