"""FourYearPlanner — UC-9: cross-semester planning with prerequisite validation.

Owner: 張呈義
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.core.student import Student


@dataclass(frozen=True)
class PlannedCourse:
    """A course planned for a specific future semester."""
    course: BaseCourse
    semester_index: int  # 0-7 for freshman fall to senior spring


class FuturePlanner:
    """Aggregate root for UC-9.

    Manages a student's long-term plan across 8 semesters.
    """

    def __init__(self, student: Student) -> None:
        self.student = student
        # Map semester_index (0-7) to list of courses
        self.plan: dict[int, list[BaseCourse]] = {i: [] for i in range(8)}

    def add_course(self, semester_index: int, course: BaseCourse) -> None:
        """Add a course to a future semester.

        Args:
            semester_index: 0 to 7.
            course: The course to add.
        """
        if not (0 <= semester_index <= 7):
            raise ValueError("Semester index must be between 0 and 7")

        if course in self.plan[semester_index]:
            return

        self.plan[semester_index].append(course)

    def remove_course(self, semester_index: int, course: BaseCourse) -> None:
        """Remove a course from a future semester."""
        if course in self.plan[semester_index]:
            self.plan[semester_index].remove(course)

    def validate_prerequisites(self) -> list[str]:
        """Check if all planned courses have their prerequisites met.

        Returns:
            A list of error messages.
        """
        errors = []
        taken_codes = {c.code for c in self.student.enrolled_courses}

        for i in range(8):
            for course in self.plan[i]:
                for prereq_code in course.prereqs:
                    if prereq_code not in taken_codes:
                        errors.append(
                            f"課程 {course.name} ({course.code}) 的先修課 {prereq_code} 尚未修習。"
                        )
            for course in self.plan[i]:
                taken_codes.add(course.code)
        return errors

    def get_total_credits(self) -> int:
        """Sum credits across all planned semesters."""
        return sum(
            course.credits
            for semester_courses in self.plan.values()
            for course in semester_courses
        )
