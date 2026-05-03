"""ORM <-> domain conversion for core entities.

This is the boundary: views.py call these to materialize domain objects from
ORM rows, do business logic, then persist results back via the inverse path.
"""
from __future__ import annotations

from apps.core.models import CourseRecord, TeacherRecord
from domain.core.course import (
    BaseCourse,
    ElectiveCourse,
    GeneralEduCourse,
    RequiredCourse,
)
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot, WeekParity


def teacher_record_to_domain(record: TeacherRecord) -> Teacher:
    return Teacher(
        name=record.name,
        email=record.email,
        department=record.department,
        title=record.title,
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
