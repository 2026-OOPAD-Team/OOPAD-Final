"""Smoke tests for core ORM models."""
import pytest

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord

pytestmark = pytest.mark.django_db


def test_teacher_record_round_trip() -> None:
    t = TeacherRecord.objects.create(
        name="林軒田", email="lin@ntnu.edu.tw", department="CSIE", title="教授",
    )
    fetched = TeacherRecord.objects.get(pk=t.pk)
    assert fetched.name == "林軒田"


def test_course_record_with_teacher() -> None:
    t = TeacherRecord.objects.create(
        name="A", email="a@ntnu.edu.tw", department="CSIE", title="教授",
    )
    c = CourseRecord.objects.create(
        code="CSIE2030", name="資料結構", credits=3, teacher=t, category="required",
        prereq_codes=[], timeslots=[{"day": 1, "period": 3, "parity": "both"}],
    )
    assert c.teacher.name == "A"


def test_student_record() -> None:
    s = StudentRecord.objects.create(
        student_id="41143203s", name="黃以謙", department="CSIE", grade=2,
    )
    assert s.student_id == "41143203s"
