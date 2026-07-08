"""Smoke tests for the seed_data management command (real-catalog v2).

The seed references REAL NTNU course codes (CSU/CSC/01UG) only; the old
invented CSIE*/MATH*/GETW* demo catalog is cleaned up on every run.
"""
import io

import pytest
from django.core.management import call_command

from apps.core import semester as current_semester
from apps.core.management.commands.seed_data import COURSES, REAL_MAJOR_CODE
from apps.core.models import (
    CourseOffering,
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.graduation.models import (
    GraduationRequirementRecord,
    StudentCreditBucketRecord,
    StudentIdentityRecord,
)

pytestmark = pytest.mark.django_db


def test_seed_data_populates_db() -> None:
    out = io.StringIO()
    call_command("seed_data", stdout=out)

    assert TeacherRecord.objects.count() == 10
    assert CourseRecord.objects.count() == len(COURSES)
    assert StudentRecord.objects.count() == 6

    # Real catalog identity: 資料結構 is CSU0013, not the old fake CSIE2030.
    course = CourseRecord.objects.get(code="CSU0013")
    assert course.name == "資料結構"
    assert course.credits == 3
    assert course.category == "required"
    assert course.timeslots  # non-empty
    assert not CourseRecord.objects.filter(code__startswith="CSIE").exists()
    assert not CourseRecord.objects.filter(code__startswith="GETW").exists()


def test_bulk_demo_stats_cover_every_seed_course(monkeypatch) -> None:
    """Demo enrichment: every curated seed course carries a grade row
    and at least two reviews so rating sorts / A+ filters demo well.

    Synthetic stats are gated (F02) — opt in via the env flag."""
    monkeypatch.setenv("DJANGO_SEED_DEMO_STATS", "1")
    from apps.core.management.commands.seed_data import COURSES
    from apps.reviews.models import GradeDistributionRecord, ReviewRecord

    call_command("seed_data", stdout=io.StringIO())
    for data in COURSES:
        assert GradeDistributionRecord.objects.filter(
            course__code=data["code"],
        ).exists(), f"{data['code']} missing grade distribution"
        assert ReviewRecord.objects.filter(
            course__code=data["code"],
        ).count() >= 2, f"{data['code']} missing bulk reviews"


def test_bulk_grade_rows_use_fraction_scale_and_keep_curated_values(
    monkeypatch,
) -> None:
    """Bulk rows must store 0-1 fractions on semester-string years like
    every other writer, and must never clobber a curated row."""
    monkeypatch.setenv("DJANGO_SEED_DEMO_STATS", "1")
    from apps.core.management.commands.seed_data import GRADE_DISTRIBUTIONS
    from apps.reviews.models import GradeDistributionRecord

    call_command("seed_data", stdout=io.StringIO())
    curated_codes = {d["code"] for d in GRADE_DISTRIBUTIONS}
    bulk_rows = GradeDistributionRecord.objects.exclude(
        course__code__in=curated_codes,
    )
    assert bulk_rows.exists()
    for row in bulk_rows:
        assert 0.0 < row.a_plus_rate <= 1.0, f"{row.course.code} not a fraction"
        assert row.year == "113-1"
    # Curated values survive the bulk pass untouched.
    curated = GradeDistributionRecord.objects.get(
        course__code="CSU0013", year="114-1",
    )
    assert curated.a_plus_rate == 0.18


def test_bulk_pass_heals_mis_scaled_rows(monkeypatch) -> None:
    """The first bulk deploy wrote 0-100 ints under a bare "113" year;
    re-seeding must remove them."""
    monkeypatch.setenv("DJANGO_SEED_DEMO_STATS", "1")
    from apps.reviews.models import GradeDistributionRecord

    call_command("seed_data", stdout=io.StringIO())
    course = CourseRecord.objects.get(code="CSU0013")
    GradeDistributionRecord.objects.create(
        course=course, year="113",
        a_plus_rate=35, a_rate=25, b_rate=20, c_or_lower_rate=20,
    )
    call_command("seed_data", "--force", stdout=io.StringIO())
    assert not GradeDistributionRecord.objects.filter(year="113").exists()


def test_bulk_demo_stats_are_idempotent(monkeypatch) -> None:
    """Re-seeding must not duplicate the generated rows — values derive
    from the course-code hash and upsert on natural keys. Use --force so
    the (gated) generation actually re-runs on the second pass."""
    monkeypatch.setenv("DJANGO_SEED_DEMO_STATS", "1")
    from apps.reviews.models import GradeDistributionRecord, ReviewRecord

    call_command("seed_data", stdout=io.StringIO())
    first = (ReviewRecord.objects.count(), GradeDistributionRecord.objects.count())
    call_command("seed_data", "--force", stdout=io.StringIO())
    assert first == (
        ReviewRecord.objects.count(),
        GradeDistributionRecord.objects.count(),
    )


def test_demo_students_attach_to_the_real_imported_major() -> None:
    call_command("seed_data", stdout=io.StringIO())
    requirement = GraduationRequirementRecord.objects.get(code=REAL_MAJOR_CODE)
    # Imported from the committed 課程架構 JSON, not hand-written.
    assert requirement.name == "資訊工程學系（115）"
    assert requirement.total_required_credits == 128
    student = StudentRecord.objects.get(student_id="41143203s")
    assert StudentIdentityRecord.objects.filter(
        student=student, requirement=requirement,
    ).exists()
    # The pre-v3 hand-written major is gone.
    assert not GraduationRequirementRecord.objects.filter(
        code="CSIE-MAJOR-113",
    ).exists()


def test_legacy_handwritten_major_is_cleaned_up() -> None:
    legacy = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="CSIE-MAJOR-113", name="資工學系主修",
        academic_year=113, total_required_credits=128,
    )
    student = StudentRecord.objects.create(
        student_id="zz998", name="舊主修學生", department="CSIE", grade=2,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=legacy)
    call_command("seed_data", stdout=io.StringIO())
    assert not GraduationRequirementRecord.objects.filter(
        code="CSIE-MAJOR-113",
    ).exists()


def test_demo_teacher_owns_uc18_courses() -> None:
    call_command("seed_data", stdout=io.StringIO())
    for code in ("CSU0018", "CSC0005"):
        assert CourseRecord.objects.get(code=code).teacher.email == "lin@ntnu.edu.tw"


def test_credit_buckets_derive_from_completed_timeline() -> None:
    call_command("seed_data", stdout=io.StringIO())
    student = StudentRecord.objects.get(student_id="41143203s")
    buckets = {
        b.code_prefix: b.earned_credits
        for b in StudentCreditBucketRecord.objects.filter(student=student)
    }
    # Completed rows: CSU0001+CSU0002+CSU0013 = 9; 01UG003/004/006 = 6.
    assert buckets == {"CSU": 9, "01UG": 6}


def test_current_term_enrollments_are_114_2() -> None:
    call_command("seed_data", stdout=io.StringIO())
    enrolled = StudentCourseEnrollmentRecord.objects.filter(
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    assert enrolled.exists()
    assert set(enrolled.values_list("semester", flat=True)) == {"114-2"}


def test_seed_creates_core_offering_for_current_term_courses() -> None:
    """F16 gate consistency: the direct-enroll offering gate reads
    ``core.CourseOffering`` for the current semester, but the selectable
    catalog is ``CourseRecord``. seed_data must build current-term
    ``core.CourseOffering`` rows for every seeded course that runs this
    term, or the gate 409s every legitimate enroll on a seeded DB.
    """
    call_command("seed_data", stdout=io.StringIO())
    # CSU0018 (演算法) runs 114-2 in COURSE_OFFERINGS — it must have a
    # current-term core.CourseOffering so the gate lets it through.
    assert CourseOffering.objects.filter(
        course_code="CSU0018",
        year=current_semester.YEAR,
        term=current_semester.TERM,
    ).exists()
    # CSU0013 (資料結構) is an autumn-only course (114-1, never 114-2);
    # it correctly gets NO current-term offering.
    assert not CourseOffering.objects.filter(
        course_code="CSU0013",
        year=current_semester.YEAR,
        term=current_semester.TERM,
    ).exists()


def test_seeded_current_term_course_can_be_enrolled(client) -> None:
    """End-to-end: a demo student directly enrolling a seeded course that
    runs this term is allowed (not falsely blocked by the offering gate).

    41143205s is not already in 01UG004 (音樂鑑賞, no prereq, unlimited
    capacity, offered 114-2) and has no timeslot clash with it, so the
    only thing that could block the enroll is a missing offering row.
    """
    import json

    from django.contrib.auth.models import User

    call_command("seed_data", stdout=io.StringIO())
    user = User.objects.get(username="41143205s")
    client.force_login(user)
    response = client.post(
        "/planner/enroll/",
        data=json.dumps({"course_code": "01UG004"}),
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["ok"] is True
    assert StudentCourseEnrollmentRecord.objects.filter(
        student__student_id="41143205s",
        course__code="01UG004",
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    ).exists()


def test_seed_data_is_idempotent() -> None:
    call_command("seed_data", stdout=io.StringIO())
    first_counts = (
        TeacherRecord.objects.count(),
        CourseRecord.objects.count(),
        StudentRecord.objects.count(),
        StudentCourseEnrollmentRecord.objects.count(),
        StudentCreditBucketRecord.objects.count(),
    )
    call_command("seed_data", stdout=io.StringIO())
    second_counts = (
        TeacherRecord.objects.count(),
        CourseRecord.objects.count(),
        StudentRecord.objects.count(),
        StudentCourseEnrollmentRecord.objects.count(),
        StudentCreditBucketRecord.objects.count(),
    )
    assert first_counts == second_counts


def test_reseeding_keeps_demo_password_hash_stable() -> None:
    """seed_data runs in the deploy preDeployCommand on every push. It must
    not re-hash an unchanged demo password — doing so rotates each user's
    session auth hash (HMAC of the password field) and force-logs-out every
    logged-in user on every deploy."""
    from django.contrib.auth.models import User

    usernames = ["41143203s", "lin@ntnu.edu.tw", "admin"]
    call_command("seed_data", stdout=io.StringIO())
    before = {
        u.username: u.password
        for u in User.objects.filter(username__in=usernames)
    }
    call_command("seed_data", stdout=io.StringIO())
    for username, hash_before in before.items():
        hash_after = User.objects.get(username=username).password
        assert hash_after == hash_before, (
            f"{username} password re-hashed on re-seed → live sessions drop"
        )
    # The password must still authenticate after the guarded path.
    assert User.objects.get(username="41143203s").check_password("demo1234")


def test_seed_data_reset_clears_then_repopulates() -> None:
    call_command("seed_data", stdout=io.StringIO())
    call_command("seed_data", "--reset", stdout=io.StringIO())
    assert TeacherRecord.objects.count() == 10
    assert CourseRecord.objects.count() == len(COURSES)
    assert StudentRecord.objects.count() == 6


def test_legacy_fake_catalog_is_cleaned_up() -> None:
    # Simulate a database carrying the pre-v2 invented demo course.
    legacy = CourseRecord.objects.create(
        code="CSIE2030", name="資料結構", credits=3, category="required",
    )
    student = StudentRecord.objects.create(
        student_id="zz999", name="舊資料學生", department="CSIE", grade=2,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=legacy, semester="113-1",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
    )
    call_command("seed_data", stdout=io.StringIO())
    assert not CourseRecord.objects.filter(code="CSIE2030").exists()
    assert not StudentCourseEnrollmentRecord.objects.filter(
        course__code="CSIE2030",
    ).exists()


def test_seed_does_not_overwrite_imported_catalog_rows() -> None:
    # The importer's row is the source of truth; seeding must not clobber it.
    CourseRecord.objects.create(
        code="CSU0013", name="資料結構（進階班）", credits=3, category="required",
    )
    call_command("seed_data", stdout=io.StringIO())
    assert CourseRecord.objects.get(code="CSU0013").name == "資料結構（進階班）"
