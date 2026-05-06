"""SyllabusUpdate — UC-19: teacher publishes syllabus changes, students notified.

Subject side of an Observer Pattern. The owner fills in publish;
notify is inherited from Subject.

Owner: 周星瑀 (Group H)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from domain.core.observer import Event, Subject

if TYPE_CHECKING:
    from domain.core.course import BaseCourse


@dataclass(frozen=True)
class SyllabusChangedEvent(Event):
    """Emitted when a teacher publishes a syllabus change."""

    course_code: str
    changes: dict[str, Any] = field(default_factory=dict)


class SyllabusUpdate(Subject):
    """Teacher-side aggregate root for syllabus updates."""

    def publish(self, course: BaseCourse | None, changes: dict[str, Any]) -> None:
        """Publish a syllabus change and notify all subscribed students.

        Should call self.notify(SyllabusChangedEvent(...)).
        Owner: 周星瑀
        """
        # raise NotImplementedError("UC-19 待 周星瑀 實作")
        if not changes:
            raise ValueError("changes must not be empty")

        if course is None:
            raise ValueError("course must not be None")

        self.notify(
            SyllabusChangedEvent(
                course_code=course.code,
                changes=changes,
            )
        )
