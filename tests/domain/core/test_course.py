"""Tests for BaseCourse + 3 concrete subclasses."""
import pytest

from domain.core.course import (
    BaseCourse,
    ElectiveCourse,
    GeneralEduCourse,
    RequiredCourse,
)
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot


def _make_required(teacher: Teacher, slots: list[TimeSlot]) -> RequiredCourse:
    return RequiredCourse(
        code="CSIE2030",
        name="資料結構",
        credits=3,
        timeslots=tuple(slots),
        prereqs=(),
        teacher=teacher,
    )


def test_basecourse_is_abstract() -> None:
    with pytest.raises(TypeError):
        BaseCourse(  # type: ignore[abstract]
            code="X", name="Y", credits=3, timeslots=(), prereqs=(), teacher=None,
        )


def test_required_course_get_credits(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    c = _make_required(teacher, [slot_mon_3])
    assert c.get_credits() == 3


def test_two_courses_at_same_slot_conflict(
    teacher: Teacher, slot_mon_3: TimeSlot
) -> None:
    a = _make_required(teacher, [slot_mon_3])
    b = ElectiveCourse(
        code="CSIE3210", name="演算法", credits=3,
        timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
    )
    assert a.conflicts(b) is True


def test_two_courses_at_different_slots_do_not_conflict(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_tue_3: TimeSlot
) -> None:
    a = _make_required(teacher, [slot_mon_3])
    b = _make_required(teacher, [slot_tue_3])
    assert a.conflicts(b) is False


def test_general_edu_course_is_concrete(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    c = GeneralEduCourse(
        code="GETW1102", name="臺灣文學概論", credits=2,
        timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
    )
    assert c.get_credits() == 2


def test_avg_rating_default_zero_when_no_reviews(
    teacher: Teacher, slot_mon_3: TimeSlot
) -> None:
    c = _make_required(teacher, [slot_mon_3])
    assert c.get_avg_rating() == 0.0


def test_negative_credits_rejected(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    with pytest.raises(ValueError):
        RequiredCourse(
            code="X", name="Y", credits=-1,
            timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
        )


def test_get_grade_dist_default_empty(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    c = _make_required(teacher, [slot_mon_3])
    dist = c.get_grade_dist()
    assert dist.a_plus_pct == 0.0
    assert dist.a_pct == 0.0
    assert dist.fail_pct == 0.0


def test_required_course_category_label(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    c = _make_required(teacher, [slot_mon_3])
    assert c.category_label() == "必修"


def test_elective_course_category_label(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    c = ElectiveCourse(
        code="CSIE3210", name="演算法", credits=3,
        timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
    )
    assert c.category_label() == "選修"


def test_general_edu_course_category_label(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    c = GeneralEduCourse(
        code="GETW1102", name="臺灣文學概論", credits=2,
        timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
    )
    assert c.category_label() == "通識"
