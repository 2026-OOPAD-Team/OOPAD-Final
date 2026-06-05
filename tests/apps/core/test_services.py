"""Tests for core services — ORM <-> domain conversion."""
import pytest

from apps.core.models import CourseRecord, TeacherRecord
from apps.core.services import course_record_to_domain, teacher_record_to_domain
from domain.core.course import RequiredCourse
from domain.core.teacher import Teacher

pytestmark = pytest.mark.django_db


def test_teacher_record_to_domain() -> None:
    record = TeacherRecord.objects.create(
        name="林軒田", email="lin@ntnu.edu.tw", department="CSIE", title="教授",
    )
    teacher = teacher_record_to_domain(record)
    assert isinstance(teacher, Teacher)
    assert teacher.name == "林軒田"


def test_teacher_record_to_domain_handles_none() -> None:
    """CourseRecord.teacher is a nullable FK; a null must yield a
    placeholder Teacher rather than dereferencing None and 500-ing."""
    teacher = teacher_record_to_domain(None)
    assert isinstance(teacher, Teacher)
    assert teacher.name == "未定教師"
    assert teacher.email.endswith(".invalid")


def test_course_record_to_domain_with_null_teacher() -> None:
    """A course with no instructor FK hydrates without raising."""
    record = CourseRecord.objects.create(
        code="GE0001", name="無師課程", credits=2, teacher=None, category="ge",
        timeslots=[{"day": 2, "period": 5, "parity": "both"}],
    )
    course = course_record_to_domain(record)
    assert course.teacher.name == "未定教師"


def test_course_record_to_domain_required() -> None:
    t = TeacherRecord.objects.create(
        name="X", email="x@ntnu.edu.tw", department="CSIE", title="教授",
    )
    record = CourseRecord.objects.create(
        code="CSIE2030", name="資料結構", credits=3, teacher=t, category="required",
        prereq_codes=["CSIE1001"],
        timeslots=[{"day": 1, "period": 3, "parity": "both"}],
    )
    course = course_record_to_domain(record)
    assert isinstance(course, RequiredCourse)
    assert course.code == "CSIE2030"
    assert course.prereqs == ("CSIE1001",)
    assert len(course.timeslots) == 1
