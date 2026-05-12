"""Tests for TimetableVersionRecord persistence helpers.

Covers save_planner_versions / load_planner_versions /
load_active_planner_version — the UC-16 (Calendar sync) and
UC-4 / UC-5 cross-session prerequisite.
"""
from __future__ import annotations

import pytest

from apps.core.models import StudentRecord, TeacherRecord
from apps.planner.models import TimetableVersionRecord
from apps.planner.services import (
    load_active_planner_version,
    load_planner_versions,
    save_planner_versions,
)
from domain.core.student import Student
from domain.graduation.tracker import DeficitReport, GraduationTracker
from domain.planner.timetable_planner import TimetablePlanner
from domain.planner.timetable_version import TimetableVersion

pytestmark = pytest.mark.django_db


class _NoOpTracker(GraduationTracker):
    def evaluate(self, version: TimetableVersion) -> DeficitReport:
        return DeficitReport(per_identity={}, can_graduate=True)


def _student_record() -> StudentRecord:
    TeacherRecord.objects.create(
        name="林教授", email="lin@ntnu.edu.tw", department="CSIE", title="教授",
    )
    return StudentRecord.objects.create(
        student_id="s001", name="黃以謙", department="CSIE", grade=2,
    )


def _planner(student_record: StudentRecord) -> TimetablePlanner:
    domain_student = Student(
        student_id=student_record.student_id,
        name=student_record.name,
        department=student_record.department,
        grade=student_record.grade,
    )
    return TimetablePlanner(domain_student, _NoOpTracker())


def test_save_creates_rows_for_every_version() -> None:
    student = _student_record()
    planner = _planner(student)
    planner.save_version(TimetableVersion(version_id="v1", course_codes=("A",)))
    planner.save_version(TimetableVersion(version_id="v2", course_codes=("A", "B")))

    save_planner_versions(student, planner, semester="2026-1")

    rows = TimetableVersionRecord.objects.filter(student=student).order_by("version_id")
    assert [r.version_id for r in rows] == ["v1", "v2"]
    assert rows[0].course_codes == ["A"]
    assert rows[1].course_codes == ["A", "B"]
    assert rows[0].semester == "2026-1"


def test_save_marks_active_version() -> None:
    student = _student_record()
    planner = _planner(student)
    planner.save_version(TimetableVersion(version_id="v1", course_codes=("A",)))
    planner.save_version(TimetableVersion(version_id="v2", course_codes=("B",)))

    save_planner_versions(student, planner)

    actives = TimetableVersionRecord.objects.filter(
        student=student, is_active=True,
    )
    assert actives.count() == 1
    assert actives.first().version_id == "v2"  # last save wins on planner


def test_save_is_idempotent_and_updates_in_place() -> None:
    student = _student_record()
    planner = _planner(student)
    planner.save_version(TimetableVersion(version_id="v1", course_codes=("A",)))

    save_planner_versions(student, planner)
    first_row = TimetableVersionRecord.objects.get(student=student, version_id="v1")

    # Save again with the same version_id but new course list.
    planner.save_version(TimetableVersion(version_id="v1", course_codes=("A", "B")))
    save_planner_versions(student, planner)

    second_row = TimetableVersionRecord.objects.get(student=student, version_id="v1")
    assert second_row.pk == first_row.pk
    assert second_row.course_codes == ["A", "B"]


def test_save_prunes_versions_dropped_from_planner() -> None:
    student = _student_record()
    planner = _planner(student)
    planner.save_version(TimetableVersion(version_id="v1", course_codes=("A",)))
    planner.save_version(TimetableVersion(version_id="v2", course_codes=("B",)))
    save_planner_versions(student, planner)
    assert TimetableVersionRecord.objects.filter(student=student).count() == 2

    # Undo: planner now only has v1; v2 should be pruned from DB.
    planner.undo()
    save_planner_versions(student, planner)

    rows = TimetableVersionRecord.objects.filter(student=student)
    assert [r.version_id for r in rows] == ["v1"]


def test_load_returns_domain_versions() -> None:
    student = _student_record()
    TimetableVersionRecord.objects.create(
        student=student, version_id="v1",
        course_codes=["CSIE2030", "CSIE3210"], is_active=True,
    )
    TimetableVersionRecord.objects.create(
        student=student, version_id="v2", course_codes=["MATH2010"],
    )

    versions = load_planner_versions(student)

    assert {v.version_id for v in versions} == {"v1", "v2"}
    v1 = next(v for v in versions if v.version_id == "v1")
    assert v1.course_codes == ("CSIE2030", "CSIE3210")


def test_load_active_returns_only_active_one() -> None:
    student = _student_record()
    TimetableVersionRecord.objects.create(
        student=student, version_id="v1", course_codes=["A"],
    )
    TimetableVersionRecord.objects.create(
        student=student, version_id="v2", course_codes=["B"], is_active=True,
    )

    active = load_active_planner_version(student)
    assert active is not None
    assert active.version_id == "v2"
    assert active.course_codes == ("B",)


def test_load_active_returns_none_when_no_active_row() -> None:
    student = _student_record()
    TimetableVersionRecord.objects.create(
        student=student, version_id="v1", course_codes=["A"],
    )
    assert load_active_planner_version(student) is None
