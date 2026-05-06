"""Smoke test for StudentCourseEnrollmentRecord."""
import pytest

from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)

pytestmark = pytest.mark.django_db


def test_enrollment_round_trip() -> None:
    teacher = TeacherRecord.objects.create(
        name="X", email="x@ntnu.edu.tw", department="CSIE", title="教授",
    )
    course = CourseRecord.objects.create(
        code="CSIE2030", name="資料結構", credits=3, teacher=teacher, category="required",
    )
    student = StudentRecord.objects.create(
        student_id="41143203s", name="Test", department="CSIE", grade=2,
    )
    enrollment = StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course,
        semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    assert enrollment.status == "enrolled"
    assert StudentCourseEnrollmentRecord.objects.count() == 1


def test_unique_student_course_semester_enforced() -> None:
    from django.db import IntegrityError
    teacher = TeacherRecord.objects.create(
        name="Y", email="y@ntnu.edu.tw", department="CSIE", title="教授",
    )
    course = CourseRecord.objects.create(
        code="CSIE3210", name="演算法", credits=3, teacher=teacher, category="required",
    )
    student = StudentRecord.objects.create(
        student_id="41143204s", name="Test", department="CSIE", grade=2,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    with pytest.raises(IntegrityError):
        StudentCourseEnrollmentRecord.objects.create(
            student=student, course=course, semester="113-2",
            status=StudentCourseEnrollmentRecord.Status.PLANNED,
        )
