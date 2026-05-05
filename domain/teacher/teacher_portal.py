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
    def get_course_review_statistics(self, reviews: list[object]) -> dict[str, float]:
        """UC-20. Calculate four-dimension review statistics."""
        if not reviews:
            return {
                "workload": 0.0,
                "difficulty": 0.0,
                "clarity": 0.0,
                "gain": 0.0,
            }

        dimensions = ["workload", "difficulty", "clarity", "gain"]

        totals = {dimension: 0.0 for dimension in dimensions}

        for review in reviews:
            for dimension in dimensions:
                score = getattr(review, dimension)

                if score < 1 or score > 5:
                    raise ValueError("review score must be between 1 and 5")

                totals[dimension] += score

        return {
            dimension: round(totals[dimension] / len(reviews), 2)
            for dimension in dimensions
        }
    
    def list_anonymous_review_comments(self, reviews: list[object]) -> list[str]:
        """UC-20. Return anonymous non-empty review comments."""
        comments: list[str] = []

        for review in reviews:
            comment = getattr(review, "comment", "")
            is_anonymous = getattr(review, "is_anonymous", False)

            if is_anonymous and comment:
                comments.append(comment)

        return comments
    
    def get_grade_trend(self, records: list[object]) -> list[dict[str, float | str]]:
        """UC-20. Return yearly grade distribution trend."""
        trend: list[dict[str, float | str]] = []

        for record in records:
            total = (
                record.a_plus_rate
                + record.a_rate
                + record.b_rate
                + record.c_or_lower_rate
            )

            if round(total, 2) != 1.0:
                raise ValueError("grade distribution rates must sum to 1.0")

            trend.append(
                {
                    "year": record.year,
                    "a_plus_rate": record.a_plus_rate,
                    "a_rate": record.a_rate,
                    "b_rate": record.b_rate,
                    "c_or_lower_rate": record.c_or_lower_rate,
                }
            )

        return trend