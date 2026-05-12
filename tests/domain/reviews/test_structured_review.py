"""Behavior tests for StructuredReview (UC-13 6-section review)."""
from __future__ import annotations

import pytest

from domain.core.course import RequiredCourse
from domain.core.student import Student
from domain.core.teacher import Teacher
from domain.reviews.course_rating import CourseRating
from domain.reviews.structured_review import SECTION_LABELS, StructuredReview


@pytest.fixture
def teacher() -> Teacher:
    return Teacher(name="林軒田", email="lin@ntnu.edu.tw", department="CSIE", title="教授")


@pytest.fixture
def student() -> Student:
    return Student(student_id="s1", name="Tester", department="CSIE", grade=2)


def _course(teacher: Teacher) -> RequiredCourse:
    return RequiredCourse(
        code="CSIE2030", name="資料結構", credits=3,
        timeslots=(), prereqs=(), teacher=teacher,
    )


def _full_sections(
    verdict_text: str = "整體相當推薦，重觀念輕計算，給分中等，作業量適中可消化。",
) -> dict[str, str]:
    return {
        "content": "從 array 講到紅黑樹，內容紮實。",
        "teaching": "板書清楚，會帶範例。",
        "material": "課本 CRLR 第 3 版。",
        "homework": "每週一次 programming，分量適中。",
        "grade": "HW 30 / 期中 30 / 期末 35 / 出席 5",
        "verdict": verdict_text,
    }


def _build(teacher, student, *, sections=None, semester="113-1") -> StructuredReview:
    return StructuredReview(
        course=_course(teacher), author=student,
        rating=CourseRating(
            course=_course(teacher), author=student,
            teaching_quality=4, content_depth=5,
            workload=3, grading_sweetness=4,
        ),
        sections=sections if sections is not None else _full_sections(),
        semester=semester,
        persister=lambda _: None,
    )


def test_publish_calls_validate_then_persist(teacher, student) -> None:
    collected: list[StructuredReview] = []
    review = _build(teacher, student)
    review.persister = collected.append
    review.publish()
    assert collected == [review]
    # The embedded rating gets validated + overall computed.
    assert review.rating.rating == 4


def test_validate_requires_embedded_rating(teacher, student) -> None:
    review = StructuredReview(
        course=_course(teacher), author=student,
        rating=None,
        sections=_full_sections(),
        semester="113-1",
        persister=lambda _: None,
    )
    with pytest.raises(ValueError, match="CourseRating"):
        review.publish()


def test_validate_requires_verdict_min_length(teacher, student) -> None:
    review = _build(teacher, student, sections=_full_sections(verdict_text="太短"))
    with pytest.raises(ValueError, match="verdict"):
        review.publish()


def test_validate_rejects_unknown_section_keys(teacher, student) -> None:
    bad = _full_sections()
    bad["spoilers"] = "期末會考紅黑樹"
    review = _build(teacher, student, sections=bad)
    with pytest.raises(ValueError, match="unknown section"):
        review.publish()


def test_validate_rejects_overlong_section(teacher, student) -> None:
    huge = _full_sections()
    huge["content"] = "x" * 5000
    review = _build(teacher, student, sections=huge)
    with pytest.raises(ValueError, match="too long"):
        review.publish()


def test_validate_fills_missing_sections_with_empty_strings(teacher, student) -> None:
    minimal = {"verdict": "推薦修課，內容紮實，期末考有點難但給分還算合理。"}
    review = _build(teacher, student, sections=minimal)
    review.publish()
    # All 6 keys should be present after validate, even if blank.
    assert set(review.sections.keys()) == set(SECTION_LABELS)
    assert review.sections["content"] == ""
    assert review.sections["verdict"].startswith("推薦修課")


def test_semester_must_match_embedded_rating(teacher, student) -> None:
    review = _build(teacher, student, semester="113-1")
    review.rating.semester = "112-2"
    with pytest.raises(ValueError, match="semester"):
        review.publish()


def test_semester_propagates_to_rating_when_blank(teacher, student) -> None:
    review = _build(teacher, student, semester="113-1")
    review.rating.semester = ""  # not set on rating
    review.publish()
    assert review.rating.semester == "113-1"  # auto-propagated


def test_persist_without_persister_raises(teacher, student) -> None:
    review = _build(teacher, student)
    review.persister = None
    with pytest.raises(NotImplementedError, match="persister"):
        review.publish()


def test_validate_requires_semester(teacher, student) -> None:
    review = _build(teacher, student, semester="")
    with pytest.raises(ValueError, match="semester"):
        review.publish()
