"""Smoke test for seed_data management command."""
import io

import pytest
from django.core.management import call_command

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord

pytestmark = pytest.mark.django_db


def test_seed_data_populates_db() -> None:
    out = io.StringIO()
    call_command("seed_data", stdout=out)

    # Should have populated all three models
    assert TeacherRecord.objects.count() == 10
    assert CourseRecord.objects.count() == 24
    assert StudentRecord.objects.count() == 6

    # Verify a known course exists with correct linkage
    course = CourseRecord.objects.get(code="CSIE2030")
    assert course.name == "資料結構"
    assert course.credits == 3
    assert course.category == "required"
    assert course.teacher.name == "林軒田"
    assert course.timeslots  # non-empty


def test_seed_data_is_idempotent() -> None:
    """Running twice should not create duplicates."""
    call_command("seed_data", stdout=io.StringIO())
    first_counts = (
        TeacherRecord.objects.count(),
        CourseRecord.objects.count(),
        StudentRecord.objects.count(),
    )
    call_command("seed_data", stdout=io.StringIO())
    second_counts = (
        TeacherRecord.objects.count(),
        CourseRecord.objects.count(),
        StudentRecord.objects.count(),
    )
    assert first_counts == second_counts


def test_seed_data_reset_clears_then_repopulates() -> None:
    call_command("seed_data", stdout=io.StringIO())
    call_command("seed_data", "--reset", stdout=io.StringIO())
    assert TeacherRecord.objects.count() == 10
    assert CourseRecord.objects.count() == 24
    assert StudentRecord.objects.count() == 6
