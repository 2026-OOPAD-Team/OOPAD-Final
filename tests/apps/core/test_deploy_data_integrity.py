"""F03 deployment pipeline must not overwrite user/admin-mutable data.

The Railway ``preDeployCommand`` runs ``load_ntnu_fixture``,
``seed_data`` and ``import_course_structure`` on every push. Before this
fix each of those re-asserted its bundled snapshot by primary key, so a
teacher's CourseRecord edits, a student's enrollment changes and any
manual grad-rule edits were silently reverted on the next deploy.

Fixed behaviour:
  - ``load_ntnu_fixture`` skips ``loaddata`` when CourseRecord rows
    already exist (only ``--force`` reloads).
  - ``seed_data`` runs the demo timeline (enrollments, identities,
    teacher re-point) only on a fresh DB or with ``--force``; the
    account + admin-password maintenance still runs on every deploy.
  - ``import_course_structure --from-json`` skips entries whose
    requirement already exists (only ``--force`` re-imports).
"""
from __future__ import annotations

import gzip
import io
import json
from pathlib import Path

import pytest
from django.core.management import call_command

from apps.core.management.commands.seed_data import rebase_semester
from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
)
from apps.graduation.models import GraduationRequirementRecord

pytestmark = pytest.mark.django_db

# The seeded demo timeline is authored relative to the configured term,
# so the oldest COMPLETED row moves with it; asking for a literal
# semester here would only find it while that term happened to be live.
OLDEST_COMPLETED_TERM = rebase_semester("113-1")


def _make_gz_fixture(tmp_path: Path, objects: list[dict]) -> Path:
    """Write a gzipped Django JSON fixture and return its path."""
    raw = json.dumps(objects, ensure_ascii=False).encode("utf-8")
    gz_path = tmp_path / "mini_fixture.json.gz"
    with gzip.open(gz_path, "wb") as fh:
        fh.write(raw)
    return gz_path


# ---------------------------------------------------------------------------
# F03 (a) load_ntnu_fixture
# ---------------------------------------------------------------------------
def test_load_ntnu_fixture_skips_reload_when_courses_exist(tmp_path) -> None:
    """A populated catalog must not be reloaded — that would revert a
    teacher's CourseRecord edits back to the bundled snapshot."""
    existing = CourseRecord.objects.create(
        code="CSU0018", name="ORIGINAL", credits=3, category="required",
        capacity=123,
    )
    gz = _make_gz_fixture(tmp_path, [{
        "model": "core.courserecord",
        "pk": existing.pk,
        "fields": {
            "code": "CSU0018", "school": "ntnu", "name": "REPLACED",
            "credits": 3, "category": "required", "capacity": 999,
        },
    }])
    out = io.StringIO()
    call_command("load_ntnu_fixture", "--fixture", str(gz), stdout=out)

    existing.refresh_from_db()
    assert existing.name == "ORIGINAL"
    assert existing.capacity == 123
    assert "skip" in out.getvalue().lower()


def test_load_ntnu_fixture_force_reloads_even_when_populated(tmp_path) -> None:
    CourseRecord.objects.create(
        code="CSU0018", name="ORIGINAL", credits=3, category="required",
    )
    gz = _make_gz_fixture(tmp_path, [{
        "model": "core.courserecord",
        "pk": 900001,
        "fields": {
            "code": "FIXTURED", "school": "ntnu", "name": "注入課",
            "credits": 3, "category": "elective",
        },
    }])
    call_command(
        "load_ntnu_fixture", "--force", "--fixture", str(gz),
        stdout=io.StringIO(),
    )
    assert CourseRecord.objects.filter(code="FIXTURED").exists()


def test_load_ntnu_fixture_loads_on_empty_catalog(tmp_path) -> None:
    """First deploy (no CourseRecord rows) still initialises fully."""
    gz = _make_gz_fixture(tmp_path, [{
        "model": "core.courserecord",
        "pk": 900002,
        "fields": {
            "code": "FIRSTBOOT", "school": "ntnu", "name": "初始課",
            "credits": 3, "category": "elective",
        },
    }])
    call_command("load_ntnu_fixture", "--fixture", str(gz), stdout=io.StringIO())
    assert CourseRecord.objects.filter(code="FIRSTBOOT").exists()


# ---------------------------------------------------------------------------
# F03 (c) seed_data deploy-sequence guard (the mandatory acceptance test)
# ---------------------------------------------------------------------------
def test_deploy_sequence_preserves_courserecord_and_enrollment() -> None:
    """seed → edit a CourseRecord.capacity + an enrollment → re-run
    load_ntnu_fixture and seed_data (no --force) → edits survive."""
    call_command("seed_data", stdout=io.StringIO(), stderr=io.StringIO())

    course = CourseRecord.objects.get(code="CSU0018")
    course.capacity = 777
    course.save(update_fields=["capacity"])

    student = StudentRecord.objects.get(student_id="41143203s")
    enrollment = StudentCourseEnrollmentRecord.objects.get(
        student=student, course__code="CSU0001", semester=OLDEST_COMPLETED_TERM,
    )
    enrollment.grade = "Z"
    enrollment.credits_earned = 99
    enrollment.save(update_fields=["grade", "credits_earned"])

    # Second deploy: the bundled fixture must skip (courses exist) and the
    # seed must not touch the mutated demo timeline.
    call_command("load_ntnu_fixture", stdout=io.StringIO(), stderr=io.StringIO())
    call_command("seed_data", stdout=io.StringIO(), stderr=io.StringIO())

    course.refresh_from_db()
    assert course.capacity == 777, "fixture/seed reverted a teacher's capacity edit"
    enrollment.refresh_from_db()
    assert enrollment.grade == "Z", "seed reset a student's enrollment"
    assert enrollment.credits_earned == 99


def test_seed_force_reseeds_demo_timeline() -> None:
    """--force must still re-assert the demo timeline (developer reset)."""
    call_command("seed_data", stdout=io.StringIO(), stderr=io.StringIO())
    student = StudentRecord.objects.get(student_id="41143203s")
    enrollment = StudentCourseEnrollmentRecord.objects.get(
        student=student, course__code="CSU0001", semester=OLDEST_COMPLETED_TERM,
    )
    enrollment.grade = "Z"
    enrollment.save(update_fields=["grade"])

    call_command("seed_data", "--force", stdout=io.StringIO(), stderr=io.StringIO())
    enrollment.refresh_from_db()
    assert enrollment.grade == "A", "--force did not re-seed the enrollment"


def test_seed_does_not_repoint_teacher_on_redeploy() -> None:
    """The CSU0018/CSC0005 demo re-point must not overwrite a real
    instructor link on every deploy."""
    from apps.core.models import TeacherRecord

    call_command("seed_data", stdout=io.StringIO(), stderr=io.StringIO())
    real_teacher = TeacherRecord.objects.create(
        name="真實授課者", email="real@ntnu.edu.tw", department="CSIE",
        title="教授",
    )
    course = CourseRecord.objects.get(code="CSU0018")
    course.teacher = real_teacher
    course.save(update_fields=["teacher"])

    call_command("seed_data", stdout=io.StringIO(), stderr=io.StringIO())
    course.refresh_from_db()
    assert course.teacher.email == "real@ntnu.edu.tw", (
        "re-seed re-pointed a real instructor back to the demo teacher"
    )


def test_admin_maintenance_runs_even_when_db_populated(monkeypatch) -> None:
    """The Tier 0 A admin-password hardening must run on EVERY deploy,
    independent of the F03 populated guard."""
    from django.contrib.auth.models import User

    monkeypatch.delenv("DJANGO_ADMIN_PASSWORD", raising=False)
    # First deploy initialises the DB (StudentRecord now exists).
    call_command("seed_data", stdout=io.StringIO(), stderr=io.StringIO())
    # Simulate a legacy backdoor surfacing on an already-populated site.
    admin = User.objects.get(username="admin")
    admin.set_password("demo1234")
    admin.save(update_fields=["password"])

    monkeypatch.setenv("DJANGO_ADMIN_PASSWORD", "newsecret-4471")
    call_command("seed_data", stdout=io.StringIO(), stderr=io.StringIO())

    admin.refresh_from_db()
    assert not admin.check_password("demo1234")
    assert admin.check_password("newsecret-4471")


# ---------------------------------------------------------------------------
# F03 (b) import_course_structure
# ---------------------------------------------------------------------------
def _mini_structure_json(tmp_path: Path, dept_code: str) -> Path:
    entry = {
        "dept_code": dept_code,
        "dept_name": "測試系",
        "sst": "U1",
        "cssgno": "",
        "year": 115,
        "parsed": {
            "department_name": "測試系",
            "applicable_year": 115,
            "graduation_min_credits": 100,
            "division_name": "",
            "sections": [
                {
                    "name": "系必修",
                    "min_credits": 10,
                    "courses": [{"code": "ZZ0001"}],
                },
            ],
        },
    }
    path = tmp_path / "mini_structures.json"
    path.write_text(json.dumps([entry], ensure_ascii=False), encoding="utf-8")
    return path


def test_import_course_structure_skips_existing_requirement(tmp_path) -> None:
    code = "ZZ99-U1-115"
    existing = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code=code, name="ADMIN EDITED", academic_year=115,
        total_required_credits=200,
    )
    json_path = _mini_structure_json(tmp_path, "ZZ99")
    call_command(
        "import_course_structure", "--from-json", str(json_path),
        stdout=io.StringIO(),
    )
    existing.refresh_from_db()
    assert existing.name == "ADMIN EDITED", (
        "import overwrote an existing (admin-edited) requirement"
    )


def test_import_course_structure_force_reimports(tmp_path) -> None:
    code = "ZZ99-U1-115"
    GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code=code, name="ADMIN EDITED", academic_year=115,
        total_required_credits=200,
    )
    json_path = _mini_structure_json(tmp_path, "ZZ99")
    call_command(
        "import_course_structure", "--from-json", str(json_path), "--force",
        stdout=io.StringIO(),
    )
    assert GraduationRequirementRecord.objects.get(code=code).name != "ADMIN EDITED"


def test_import_course_structure_imports_new_entries(tmp_path) -> None:
    """First import (nothing present) still creates the requirement."""
    json_path = _mini_structure_json(tmp_path, "ZZ88")
    call_command(
        "import_course_structure", "--from-json", str(json_path),
        stdout=io.StringIO(),
    )
    assert GraduationRequirementRecord.objects.filter(code="ZZ88-U1-115").exists()
