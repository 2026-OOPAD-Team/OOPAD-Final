"""ORM <-> domain conversion for core entities.

This is the boundary: views.py call these to materialize domain objects from
ORM rows, do business logic, then persist results back via the inverse path.
"""
from __future__ import annotations

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from domain.core.course import (
    BaseCourse,
    ElectiveCourse,
    GeneralEduCourse,
    RequiredCourse,
)
from domain.core.student import Student
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot, WeekParity


def teacher_record_to_domain(record: TeacherRecord) -> Teacher:
    return Teacher(
        name=record.name,
        email=record.email,
        department=record.department,
        title=record.title,
    )


def student_record_to_domain(record: StudentRecord) -> Student:
    """Convert StudentRecord ORM to domain Student object.

    ``record.enrolled_course_ids`` is expected to be ``list[int]`` of
    ``CourseRecord.id`` values for the student's CURRENT-TERM enrollment
    (used by UC-1 conflict filter and UC-3 planner). Past completed courses
    live in ``apps.graduation.StudentCompletedCourseRecord``.

    Uses ``select_related("teacher")`` to avoid N+1 queries when the caller
    later iterates ``enrolled_courses`` and reads ``teacher`` on each.
    """
    enrolled_records = (
        CourseRecord.objects
        .filter(id__in=record.enrolled_course_ids)
        .select_related("teacher")
    )
    enrolled_courses = [course_record_to_domain(c) for c in enrolled_records]

    return Student(
        student_id=record.student_id,
        name=record.name,
        department=record.department,
        grade=record.grade,
        enrolled_courses=enrolled_courses,
    )


def _timeslot_from_dict(d: dict) -> TimeSlot:
    parity = WeekParity(d.get("parity", "both"))
    return TimeSlot(day=d["day"], period=d["period"], week_parity=parity)


_CATEGORY_MAP = {
    "required": RequiredCourse,
    "elective": ElectiveCourse,
    "ge": GeneralEduCourse,
}


def course_record_to_domain(record: CourseRecord) -> BaseCourse:
    cls = _CATEGORY_MAP[record.category]
    return cls(
        code=record.code,
        name=record.name,
        credits=record.credits,
        timeslots=tuple(_timeslot_from_dict(d) for d in record.timeslots),
        prereqs=tuple(record.prereq_codes),
        teacher=teacher_record_to_domain(record.teacher),
    )
