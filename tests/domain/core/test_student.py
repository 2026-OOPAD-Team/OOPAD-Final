"""Tests for Student (domain/core/student.py)."""
from domain.core.course import RequiredCourse
from domain.core.student import Student
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot


def _student() -> Student:
    return Student(student_id="41143203s", name="黃以謙", department="CSIE", grade=2)


def test_student_has_id_and_name() -> None:
    s = _student()
    assert s.student_id == "41143203s"
    assert s.name == "黃以謙"


def test_enroll_adds_course(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    s = _student()
    c = RequiredCourse(
        code="CSIE2030", name="資料結構", credits=3,
        timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
    )
    s.enroll(c)
    assert c in s.enrolled_courses


def test_enroll_idempotent(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    s = _student()
    c = RequiredCourse(
        code="CSIE2030", name="資料結構", credits=3,
        timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
    )
    s.enroll(c)
    s.enroll(c)
    assert s.enrolled_courses.count(c) == 1


def test_total_credits_sums_enrolled(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    s = _student()
    c1 = RequiredCourse(
        code="A", name="A", credits=3,
        timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
    )
    s.enroll(c1)
    assert s.total_credits == 3


def test_drop_removes_enrolled_course(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    s = _student()
    c = RequiredCourse(
        code="CSIE2030", name="資料結構", credits=3,
        timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
    )
    s.enroll(c)
    s.drop(c)
    assert c not in s.enrolled_courses


def test_drop_no_op_when_not_enrolled(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    s = _student()
    c = RequiredCourse(
        code="CSIE2030", name="資料結構", credits=3,
        timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
    )
    # Drop without prior enroll should not raise
    s.drop(c)
    assert s.enrolled_courses == []
