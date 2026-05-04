"""TeacherPortal — UC-18 / UC-20 teacher-side dashboard aggregate.

Owner: 周星瑀 (Group H)
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.core.teacher import Teacher

class CourseInfo:
    def __init__(
        self,
        code: str,
        name: str,
        time_slot: str,
        classroom: str,
        capacity: int,
        add_rule: str,
    ) -> None:
        self.code = code
        self.name = name
        self.time_slot = time_slot
        self.classroom = classroom
        self.capacity = capacity
        self.add_rule = add_rule
        self.students = []
        self.is_published = False

class TeacherPortal:
    """Aggregate root for a teacher's view: their courses + analytics."""

    def __init__(self, teacher: Teacher) -> None:
        self.teacher = teacher

    def list_my_courses(self) -> list[BaseCourse]:
        """UC-18 / UC-20. Owner: 周星瑀"""
        # raise NotImplementedError("UC-18 待 周星瑀 實作")
        return list(self.teacher.courses)

    def publish_course_info(self, course: BaseCourse) -> None:
        """UC-18. 發布課程資訊並通知已加入的學生。"""
        course.is_published = True

        for student in course.students:
            student.notify(f"課程 {course.name} 已發布")

    def edit_course_info(
        self,
        course: BaseCourse,
        time_slot: str | None = None,
        classroom: str | None = None,
        capacity: int | None = None,
        add_rule: str | None = None,
    ) -> None:
        """UC-18. 編輯課程資訊：時段、教室、上限、加簽規則。"""
        if capacity is not None and capacity < 0:
            raise ValueError("capacity must not be negative")

        if time_slot is not None:
            course.time_slot = time_slot

        if classroom is not None:
            course.classroom = classroom

        if capacity is not None:
            course.capacity = capacity

        if add_rule is not None:
            course.add_rule = add_rule

    def create_course(
        self,
        code: str,
        name: str,
        time_slot: str,
        classroom: str,
        capacity: int,
        add_rule: str,
    ) -> CourseInfo:
        """UC-18. 建立課程資訊：時段、教室、上限、加簽規則。"""
        if not code:
            raise ValueError("course code must not be empty")

        if capacity < 0:
            raise ValueError("capacity must not be negative")

        course = CourseInfo(
            code=code,
            name=name,
            time_slot=time_slot,
            classroom=classroom,
            capacity=capacity,
            add_rule=add_rule,
        )

        self.teacher.courses.append(course)

        return course

