"""TeacherPortal — UC-18 / UC-20 teacher-side dashboard aggregate.

Owner: 周星瑀 (Group H)
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.core.teacher import Teacher


class TeacherPortal:
    """Aggregate root for a teacher's view: their courses + analytics."""

    def __init__(self, teacher: Teacher) -> None:
        self.teacher = teacher

    def list_my_courses(self) -> list[BaseCourse]:
        """UC-18 / UC-20. Owner: 周星瑀"""
        raise NotImplementedError("UC-18 待 周星瑀 實作")
