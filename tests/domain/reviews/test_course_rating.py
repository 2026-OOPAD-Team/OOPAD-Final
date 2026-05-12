"""Behavior tests for CourseRating (UC-11 4-dim numeric review)."""
from __future__ import annotations

import pytest

from domain.core.course import RequiredCourse
from domain.core.student import Student
from domain.core.teacher import Teacher
from domain.reviews.course_rating import CourseRating


def _course(teacher: Teacher) -> RequiredCourse:
    return RequiredCourse(
        code="CSIE2030",
        name="資料結構",
        credits=3,
        timeslots=(),
        prereqs=(),
        teacher=teacher,
    )


@pytest.fixture
def teacher() -> Teacher:
    return Teacher(
        name="林軒田", email="lin@ntnu.edu.tw", department="CSIE", title="教授",
    )


@pytest.fixture
def student() -> Student:
    return Student(student_id="s1", name="Tester", department="CSIE", grade=2)


def test_publish_calls_validate_then_persist(teacher, student) -> None:
    collected: list[CourseRating] = []
    rating = CourseRating(
        course=_course(teacher), author=student,
        teaching_quality=4, content_depth=5, workload=3, grading_sweetness=4,
        semester="113-1", body="解釋清楚但作業多。",
        persister=collected.append,
    )
    rating.publish()
    assert collected == [rating]
    # rating is the round-half-up of (4+5+3+4)=16, /4 = 4
    assert rating.rating == 4


def test_validate_rejects_out_of_range_dim(teacher, student) -> None:
    rating = CourseRating(
        course=_course(teacher), author=student,
        teaching_quality=6,  # out of 0-5 range
        content_depth=4, workload=3, grading_sweetness=4,
        semester="113-1",
        persister=lambda _: None,
    )
    with pytest.raises(ValueError, match="teaching_quality"):
        rating.publish()


def test_validate_rejects_negative_dim(teacher, student) -> None:
    rating = CourseRating(
        course=_course(teacher), author=student,
        teaching_quality=3, content_depth=-1, workload=2, grading_sweetness=4,
        semester="113-1",
        persister=lambda _: None,
    )
    with pytest.raises(ValueError, match="content_depth"):
        rating.publish()


def test_validate_rejects_non_int_dim(teacher, student) -> None:
    rating = CourseRating(
        course=_course(teacher), author=student,
        teaching_quality=3.5,  # float, not int  # type: ignore[arg-type]
        content_depth=4, workload=3, grading_sweetness=4,
        semester="113-1",
        persister=lambda _: None,
    )
    with pytest.raises(ValueError, match="teaching_quality"):
        rating.publish()


def test_validate_requires_semester(teacher, student) -> None:
    rating = CourseRating(
        course=_course(teacher), author=student,
        teaching_quality=4, content_depth=4, workload=3, grading_sweetness=4,
        semester="",
        persister=lambda _: None,
    )
    with pytest.raises(ValueError, match="semester"):
        rating.publish()


def test_rating_round_half_up(teacher, student) -> None:
    """Validate computes overall rating with half-up rounding."""
    # (5+5+5+0)=15, /4 = 3.75 → 4
    rating = CourseRating(
        course=_course(teacher), author=student,
        teaching_quality=5, content_depth=5, workload=5, grading_sweetness=0,
        semester="113-1",
        persister=lambda _: None,
    )
    rating.publish()
    assert rating.rating == 4

    # (3+3+3+3)=12, /4 = 3 → 3
    rating = CourseRating(
        course=_course(teacher), author=student,
        teaching_quality=3, content_depth=3, workload=3, grading_sweetness=3,
        semester="113-1",
        persister=lambda _: None,
    )
    rating.publish()
    assert rating.rating == 3


def test_persist_without_persister_raises(teacher, student) -> None:
    rating = CourseRating(
        course=_course(teacher), author=student,
        teaching_quality=4, content_depth=4, workload=3, grading_sweetness=4,
        semester="113-1",
        persister=None,
    )
    with pytest.raises(NotImplementedError, match="persister"):
        rating.publish()
