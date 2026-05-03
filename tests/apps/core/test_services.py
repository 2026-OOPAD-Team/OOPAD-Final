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
