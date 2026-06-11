"""ORM <-> domain conversion for core entities.

This is the boundary: views.py call these to materialize domain objects from
ORM rows, do business logic, then persist results back via the inverse path.
"""
from __future__ import annotations

from datetime import time
from functools import lru_cache

from apps.core.models import (
    CourseRecord,
    SchoolPeriodSchedule,
    StudentRecord,
    TeacherRecord,
)
from domain.core.course import (
    BaseCourse,
    ElectiveCourse,
    GeneralEduCourse,
    RequiredCourse,
)
from domain.core.student import Student
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot, WeekParity


def teacher_record_to_domain(record: TeacherRecord | None) -> Teacher:
    """Map a TeacherRecord to the domain Teacher.

    ``CourseRecord.teacher`` is a nullable FK (migration 0015), so a
    course imported without a resolvable instructor can carry a null
    teacher. Return a clearly-labelled placeholder rather than
    dereferencing ``None`` and 500-ing every view that hydrates the
    course (search, planner, course detail, ...).
    """
    if record is None:
        # The domain Teacher requires a syntactically-valid email, so use
        # the RFC 2606 reserved ``.invalid`` TLD as a non-routable
        # placeholder rather than an empty string.
        return Teacher(
            name="未定教師",
            email="unknown@unknown.invalid",
            department="",
            title="",
        )
    return Teacher(
        name=record.name,
        email=record.email,
        department=record.department,
        title=record.title,
    )


def _parse_clock(raw: str | None) -> time | None:
    """Parse ``"HH:MM"`` / ``"HH:MM:SS"`` strings into ``time``.

    Returns None on empty / malformed input so the caller can fall back
    to the same-school period-int comparison path.
    """
    if not raw:
        return None
    parts = raw.split(":")
    try:
        if len(parts) == 2:
            return time(int(parts[0]), int(parts[1]))
        if len(parts) >= 3:
            return time(int(parts[0]), int(parts[1]), int(parts[2]))
    except ValueError:
        return None
    return None


def _timeslot_from_dict(d: dict, *, default_school: str = "ntnu") -> TimeSlot:
    """Materialize a TimeSlot from the CourseRecord.timeslots JSON shape.

    Backward compatible: legacy rows that only carry ``day`` / ``period``
    /``parity`` produce a slot with the default school and no
    wall-clock, which keeps single-school overlap semantics. New rows
    that carry ``school`` / ``period_code`` / ``start_time`` /
    ``end_time`` produce a slot that participates in cross-school
    overlap checks.
    """
    parity = WeekParity(d.get("parity", "both"))
    school = d.get("school") or default_school
    period_code = d.get("period_code", "") or ""
    start = _parse_clock(d.get("start_time"))
    end = _parse_clock(d.get("end_time"))
    if start is not None and end is not None:
        return TimeSlot.with_window(
            day=d["day"],
            period=d["period"],
            week_parity=parity,
            school=school,
            period_code=period_code,
            start_time=start,
            end_time=end,
        )
    return TimeSlot(
        day=d["day"],
        period=d["period"],
        week_parity=parity,
        school=school,
        period_code=period_code,
    )


_CATEGORY_MAP = {
    "required": RequiredCourse,
    "elective": ElectiveCourse,
    "ge": GeneralEduCourse,
}


def course_record_to_domain(record: CourseRecord) -> BaseCourse:
    cls = _CATEGORY_MAP[record.category]
    school = getattr(record, "school", "ntnu") or "ntnu"
    # Domain courses carry the display name; the 通識 admission-cohort
    # annotation stays on the ORM row (``CourseRecord.name_annotation``)
    # and surfaces as hover info where the UI wants it.
    return cls(
        code=record.code,
        name=record.display_name,
        credits=record.credits,
        timeslots=tuple(_timeslot_from_dict(d, default_school=school) for d in record.timeslots),
        prereqs=tuple(record.prereq_codes),
        teacher=teacher_record_to_domain(record.teacher),
    )


def get_period_window(
    school: str, campus: str, period_code: str,
) -> tuple[time, time] | None:
    """Look up wall-clock ``(start, end)`` for a ``(school, campus, period_code)``.

    Falls back to ``campus=""`` (default campus) when the specific
    campus has no entry, which mirrors how ``setup_schedules`` seeds
    NTNU 校本部 under both ``""`` and ``"校本部"``.

    Returns None when the schedule is missing — callers should
    propagate that as "wall-clock unknown" rather than fabricate a
    window.
    """
    return _cached_period_window(school, campus, period_code)


@lru_cache(maxsize=512)
def _cached_period_window(
    school: str, campus: str, period_code: str,
) -> tuple[time, time] | None:
    row = (
        SchoolPeriodSchedule.objects
        .filter(school=school, campus=campus, period_code=period_code)
        .first()
    )
    if row is None and campus:
        row = (
            SchoolPeriodSchedule.objects
            .filter(school=school, campus="", period_code=period_code)
            .first()
        )
    if row is None:
        return None
    return row.start_time, row.end_time


def school_period_map(school: str, campus: str = "") -> dict[str, tuple[time, time]]:
    """Return ``{period_code: (start, end)}`` for one (school, campus).

    Used by views / templates that need the full grid up front (e.g.
    UC-1 grid headers, calendar export ICS generation). Falls back to
    the empty-campus rows when a specific campus has none.
    """
    rows = list(
        SchoolPeriodSchedule.objects
        .filter(school=school, campus=campus)
        .values_list("period_code", "start_time", "end_time")
    )
    if not rows and campus:
        rows = list(
            SchoolPeriodSchedule.objects
            .filter(school=school, campus="")
            .values_list("period_code", "start_time", "end_time")
        )
    return {code: (start, end) for code, start, end in rows}


def current_term_courses(student: StudentRecord) -> list[BaseCourse]:
    """Return BaseCourse domain objects the student is currently enrolled in."""
    # Local import to avoid circular dependency at module load time.
    from apps.core.models import StudentCourseEnrollmentRecord  # noqa: PLC0415
    enrollments = (
        StudentCourseEnrollmentRecord.objects
        .filter(student=student, status=StudentCourseEnrollmentRecord.Status.ENROLLED)
        .select_related("course__teacher")
    )
    return [course_record_to_domain(e.course) for e in enrollments]


def student_record_to_domain(record: StudentRecord) -> Student:
    """Convert StudentRecord ORM to domain Student.

    enrolled_courses is populated from StudentCourseEnrollmentRecord rows
    with status=ENROLLED. Past completed courses live in the same table
    with status=COMPLETED — query them directly when needed.
    """
    return Student(
        student_id=record.student_id,
        name=record.name,
        department=record.department,
        grade=record.grade,
        enrolled_courses=current_term_courses(record),
    )
