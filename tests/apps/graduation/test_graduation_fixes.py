"""Verification tests for the graduation-計算 fixes.

F09 UC-7 feasibility reads real 開課史 from ``core.CourseOffering``.
F10 total-credit (含自由選修) gate feeds ``can_graduate`` and feasibility.
F11 身分別 join/leave/programs recompute the credit buckets immediately.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core import semester as current_semester
from apps.core.models import (
    CourseOffering,
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
)
from apps.graduation.models import (
    GraduationRequirementRecord,
    RequirementCourseRecord,
    RequirementRuleRecord,
    StudentCreditBucketRecord,
    StudentIdentityRecord,
)
from apps.graduation.services import (
    build_graduation_plan,
    build_offering_semesters,
)

pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# F09 — real open-course history drives the offering check
# ---------------------------------------------------------------------------


def _major_with_two_required_courses() -> tuple[StudentRecord, CourseRecord, CourseRecord]:
    staple = CourseRecord.objects.create(
        code="CSU0001", name="程式設計（一）", credits=3,
        category="required", timeslots=[],
    )
    never = CourseRecord.objects.create(
        code="CSU9999", name="停開課程", credits=3,
        category="required", timeslots=[],
    )
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-115", name="資訊工程學系（115）",
        academic_year=115, total_required_credits=128,
    )
    rule = RequirementRuleRecord.objects.create(
        requirement=requirement, name="系必修課程",
        code_prefix="CSU", min_credits=15,
    )
    RequirementCourseRecord.objects.create(rule=rule, course=staple, is_required=True)
    RequirementCourseRecord.objects.create(rule=rule, course=never, is_required=True)
    student = StudentRecord.objects.create(
        student_id="fix001", name="開課學生", department="CSIE", grade=3,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)
    return student, staple, never


def test_feasibility_uses_core_offering_history_not_hand_written_records():
    # A 課程架構 staple offered every academic year in core.CourseOffering
    # (but with NO graduation.CourseOfferingRecord row) must not be flagged
    # 沒有可用開課紀錄. The heuristic also projects the yearly staple forward
    # to a future target year.
    student, staple, never = _major_with_two_required_courses()
    # The staple has to sit inside the heuristic's recent-years window,
    # which is anchored on 本學期 — literal academic years stop being
    # "recent" the moment the term rolls forward.
    year_now = current_semester.YEAR
    for year in (year_now - 3, year_now - 2, year_now - 1):
        CourseOffering.objects.create(
            school="ntnu", year=year, term=1, serial_number=f"S{year}",
            course_code="CSU0001", name="程式設計（一）", credits=3,
            category="required",
        )
    target = f"{year_now + 2}-1"

    plan = build_graduation_plan(student, target_semester=target)

    # Heuristic ran: the yearly-staple term-1 course is projected forward
    # through the target year.
    assert target in plan.course_offering_semesters["CSU0001"]
    # The never-offered course has no history at all.
    assert "CSU9999" not in plan.course_offering_semesters

    from domain.graduation.feasibility import GraduationFeasibilityChecker

    report = GraduationFeasibilityChecker().check(plan)
    reasons = {r.course_code: r.reason for r in report.risks}
    # Staple: has an offering → 尚未排入 (schedule it), NOT 沒有可用開課紀錄.
    assert "尚未排入" in reasons["CSU0001"]
    assert "沒有可用開課紀錄" not in reasons["CSU0001"]
    # Genuinely never-offered course stays correctly flagged.
    assert "沒有可用開課紀錄" in reasons["CSU9999"]


def test_build_offering_semesters_drops_stopped_ancient_offering():
    # Offered a single time long ago (105-1, strictly before whatever term
    # is current) and never since → not a recent staple, and the stale row is
    # NOT takeable, so the projection window drops it to an empty tuple. The
    # domain then correctly reports 沒有可用開課紀錄 instead of mistaking the
    # ancient row for availability.
    CourseRecord.objects.create(
        code="CSU0005", name="一次性課程", credits=3,
        category="required", timeslots=[],
    )
    CourseOffering.objects.create(
        school="ntnu", year=105, term=1, serial_number="OLD",
        course_code="CSU0005", name="一次性課程", credits=3, category="required",
    )
    result = build_offering_semesters(
        {"CSU0005"}, school="ntnu", target_semester="116-1",
    )
    assert result["CSU0005"] == ()


def _major_with_stopped_and_staple(
) -> tuple[StudentRecord, CourseRecord, CourseRecord]:
    stopped = CourseRecord.objects.create(
        code="CSU7001", name="停開必修", credits=3,
        category="required", timeslots=[],
    )
    staple = CourseRecord.objects.create(
        code="CSU7002", name="常態必修", credits=3,
        category="required", timeslots=[],
    )
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-115B", name="資訊工程學系（115B）",
        academic_year=115, total_required_credits=128,
    )
    rule = RequirementRuleRecord.objects.create(
        requirement=requirement, name="系必修課程",
        code_prefix="CSU", min_credits=6,
    )
    RequirementCourseRecord.objects.create(rule=rule, course=stopped, is_required=True)
    RequirementCourseRecord.objects.create(rule=rule, course=staple, is_required=True)
    student = StudentRecord.objects.create(
        student_id="fix002", name="開課學生2", department="CSIE", grade=3,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)
    # Stopped course: offered once, long before the current term, then never.
    CourseOffering.objects.create(
        school="ntnu", year=105, term=1, serial_number="STOP",
        course_code="CSU7001", name="停開必修", credits=3, category="required",
    )
    # Staple course: offered every recent academic year.
    for year in (112, 113, 114):
        CourseOffering.objects.create(
            school="ntnu", year=year, term=1, serial_number=f"STA{year}",
            course_code="CSU7002", name="常態必修", credits=3, category="required",
        )
    return student, stopped, staple


def test_feasibility_flags_stopped_required_course_as_no_offering():
    # A required course last offered strictly before the current term and never
    # since, unmet and unplanned, target in the future → the domain must report
    # 沒有可用開課紀錄, NOT 尚未排入.
    student, _stopped, _staple = _major_with_stopped_and_staple()
    plan = build_graduation_plan(student, target_semester="116-1")

    from domain.graduation.feasibility import GraduationFeasibilityChecker

    report = GraduationFeasibilityChecker().check(plan)
    reasons = {r.course_code: r.reason for r in report.risks}
    assert reasons["CSU7001"] == "目標畢業前沒有可用開課紀錄。"


def test_feasibility_flags_staple_required_course_as_not_scheduled():
    # A recent yearly staple, unmet and unplanned, target in the future → the
    # domain must report 尚未排入 (schedule it), NOT 沒有可用開課紀錄.
    student, _stopped, _staple = _major_with_stopped_and_staple()
    plan = build_graduation_plan(student, target_semester="116-1")

    from domain.graduation.feasibility import GraduationFeasibilityChecker

    report = GraduationFeasibilityChecker().check(plan)
    reasons = {r.course_code: r.reason for r in report.risks}
    assert reasons["CSU7002"] == "尚未排入目標畢業前的修課計畫。"


# ---------------------------------------------------------------------------
# F10 — total-credit (含自由選修) gate
# ---------------------------------------------------------------------------


def _major_full_buckets_but_total_short() -> StudentRecord:
    """系必修 bucket satisfied, but total completed < 128 (free electives短缺)."""
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-115", name="資訊工程學系（115）",
        academic_year=115, total_required_credits=128,
    )
    RequirementRuleRecord.objects.create(
        requirement=requirement, name="系必修課程",
        code_prefix="CSU", min_credits=15,
    )
    student = StudentRecord.objects.create(
        student_id="fix010", name="總學分學生", department="CSIE", grade=4,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)
    # Bucket fully satisfied (15/15) but only 122 total credits earned.
    StudentCreditBucketRecord.objects.create(
        student=student, code_prefix="CSU", earned_credits=15,
    )
    course = CourseRecord.objects.create(
        code="TOTAL122", name="總學分佔位", credits=122,
        category="required", timeslots=[],
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        credits_earned=122,
    )
    return student


def test_dashboard_can_graduate_false_when_total_credits_short(client):
    student = _major_full_buckets_but_total_short()
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)

    response = client.get(reverse("graduation:dashboard"))
    context = response.context

    # Bucket is satisfied, but total 122 < 128 → identity NOT satisfied →
    # can_graduate must be False, with a 自由選修/總學分 deficit surfaced.
    assert response.status_code == 200
    assert context["can_graduate"] is False
    free_items = [
        d for d in context["deficit_items"] if d["code_prefix"] == "FREE"
    ]
    assert len(free_items) == 1
    assert free_items[0]["credits"] == 6


def test_dashboard_can_graduate_true_when_total_and_buckets_met(client):
    student = _major_full_buckets_but_total_short()
    # Top the student up to the 128 graduation minimum.
    filler = CourseRecord.objects.create(
        code="FREE006", name="自由選修填充", credits=6,
        category="elective", timeslots=[],
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=filler, semester="114-1",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        credits_earned=6,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)

    response = client.get(reverse("graduation:dashboard"))
    context = response.context

    assert context["can_graduate"] is True
    assert not [d for d in context["deficit_items"] if d["code_prefix"] == "FREE"]


def test_feasibility_reports_total_credit_gap(rf):
    _major_full_buckets_but_total_short()
    request = rf.get("/graduation/feasibility/?target=114-2")
    request.is_mobile = False
    from apps.graduation.views import FeasibilityView

    view = FeasibilityView()
    view.setup(request)
    context = view.get_context_data()

    labels = {d["identity_name"]: d["deficit"] for d in context["credit_deficits"]}
    assert "總學分（含自由選修）" in labels
    assert labels["總學分（含自由選修）"] == 6
    assert context["feasibility_summary"]["feasible"] is False
    assert context["feasibility_summary"]["total_required_credits"] == 128


def _multi_identity_major_full_minor_short() -> StudentRecord:
    """主修 buckets satisfied (self deficit 0); 輔系 one bucket short by 10.

    Total completed is tuned so ``128 − completed − Σ bucket_deficits`` is 0:
    the aggregate bucket deficit is the 輔系's 10, completed is 118, so the
    主修 free-elective / total figure is exactly met and must show NO FREE gap.
    """
    major = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-115C", name="資訊工程學系（115C）",
        academic_year=115, total_required_credits=128,
    )
    RequirementRuleRecord.objects.create(
        requirement=major, name="系必修課程", code_prefix="CSU", min_credits=15,
    )
    minor = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MINOR,
        code="MATH-MINOR-C", name="數學輔系（C）",
        academic_year=113, total_required_credits=10,
    )
    RequirementRuleRecord.objects.create(
        requirement=minor, name="輔系必修", code_prefix="MATH", min_credits=10,
    )
    student = StudentRecord.objects.create(
        student_id="fix013", name="多身分學生", department="CSIE", grade=4,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=major)
    StudentIdentityRecord.objects.create(student=student, requirement=minor)
    # 主修 bucket full (15/15) → self deficit 0. 輔系 bucket empty → deficit 10.
    StudentCreditBucketRecord.objects.create(
        student=student, code_prefix="CSU", earned_credits=15,
    )
    # 118 total completed credits (major buckets + free electives).
    course = CourseRecord.objects.create(
        code="TOTAL118", name="總學分佔位", credits=118,
        category="required", timeslots=[],
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED, credits_earned=118,
    )
    return student


def test_dashboard_major_free_gap_matches_feasibility_for_multi_identity(client):
    # Multi-identity regression: the dashboard must subtract the AGGREGATE
    # bucket deficit (輔系's 10), not the major's own 0, so the 主修 free / 總學分
    # figure agrees with the feasibility page (both 0) rather than showing a
    # phantom 10-credit FREE gap sourced from the minor's shortfall.
    student = _multi_identity_major_full_minor_short()
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)

    context = client.get(reverse("graduation:dashboard")).context
    major_free = [
        d for d in context["deficit_items"]
        if d["code_prefix"] == "FREE" and d["identity_name"] == "資訊工程學系（115C）"
    ]
    assert major_free == []

    # The feasibility page's total-credit deficit is 0 for the same student.
    plan = build_graduation_plan(student, target_semester="116-1")
    from domain.graduation.feasibility import GraduationFeasibilityChecker

    report = GraduationFeasibilityChecker().check(plan)
    assert report.total_credit_deficit == 0


# ---------------------------------------------------------------------------
# F10 — a re-taken course counts once toward the total (no double count)
# ---------------------------------------------------------------------------


def test_total_completed_credits_counts_a_retaken_course_once():
    # (student, course, semester) is unique but a course may be re-taken for
    # grade, giving two COMPLETED rows for the SAME 3-credit course. The total
    # that feeds the F10 gate must count the course once (3), not per-row (6).
    from apps.graduation.services import load_student_total_completed_credits

    student = StudentRecord.objects.create(
        student_id="fix011", name="重修學生", department="CSIE", grade=4,
    )
    course = CourseRecord.objects.create(
        code="CSU0001", name="程式設計（一）", credits=3,
        category="required", timeslots=[],
    )
    for semester in ("112-1", "113-1"):
        StudentCourseEnrollmentRecord.objects.create(
            student=student, course=course, semester=semester,
            status=StudentCourseEnrollmentRecord.Status.COMPLETED,
            credits_earned=3,
        )

    assert load_student_total_completed_credits(student) == 3


def test_total_completed_credits_keeps_cross_school_same_code_distinct():
    # ``CourseRecord`` is unique on (school, code): two schools may share a
    # code text for genuinely different courses. The total must count BOTH
    # (3 + 3 = 6), not collapse them on ``code`` alone into a single 3.
    from apps.graduation.services import load_student_total_completed_credits

    student = StudentRecord.objects.create(
        student_id="fix014", name="跨校學生", department="CSIE", grade=4,
    )
    ntnu_course = CourseRecord.objects.create(
        code="SHARED01", school="ntnu", name="師大課程", credits=3,
        category="required", timeslots=[],
    )
    ntu_course = CourseRecord.objects.create(
        code="SHARED01", school="ntu", name="臺大課程", credits=3,
        category="required", timeslots=[],
    )
    for course in (ntnu_course, ntu_course):
        StudentCourseEnrollmentRecord.objects.create(
            student=student, course=course, semester="113-1",
            status=StudentCourseEnrollmentRecord.Status.COMPLETED, credits_earned=3,
        )

    assert load_student_total_completed_credits(student) == 6


def test_retake_does_not_inflate_total_into_false_can_graduate(client):
    # Real total is 127 (< 128), so the student cannot graduate. A single
    # re-taken 3-credit course must not push the naive sum to 130 and flip
    # can_graduate to True.
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-116", name="資訊工程學系（116）",
        academic_year=116, total_required_credits=128,
    )
    RequirementRuleRecord.objects.create(
        requirement=requirement, name="系必修課程",
        code_prefix="CSU", min_credits=3,
    )
    student = StudentRecord.objects.create(
        student_id="fix012", name="臨界學生", department="CSIE", grade=4,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)
    StudentCreditBucketRecord.objects.create(
        student=student, code_prefix="CSU", earned_credits=3,
    )
    # 124 free credits + a 3-credit course taken twice = 127 real credits.
    bulk = CourseRecord.objects.create(
        code="BULK124", name="通識填充", credits=124,
        category="elective", timeslots=[],
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=bulk, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED, credits_earned=124,
    )
    retaken = CourseRecord.objects.create(
        code="CSU0001", name="程式設計（一）", credits=3,
        category="required", timeslots=[],
    )
    for semester in ("112-1", "113-1"):
        StudentCourseEnrollmentRecord.objects.create(
            student=student, course=retaken, semester=semester,
            status=StudentCourseEnrollmentRecord.Status.COMPLETED, credits_earned=3,
        )

    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    context = client.get(reverse("graduation:dashboard")).context

    # 127 < 128 → still short → cannot graduate, with a 1-credit total gap.
    assert context["can_graduate"] is False
    free_items = [
        d for d in context["deficit_items"] if d["code_prefix"] == "FREE"
    ]
    assert len(free_items) == 1
    assert free_items[0]["credits"] == 1


# ---------------------------------------------------------------------------
# F11 — join / leave recompute the buckets immediately
# ---------------------------------------------------------------------------


def _minor_with_completed_course() -> tuple[StudentRecord, GraduationRequirementRecord]:
    """Student has already COMPLETED a MATH course before joining 數學輔系."""
    math_course = CourseRecord.objects.create(
        code="MATH2010", name="線性代數", credits=3,
        category="required", timeslots=[],
    )
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MINOR,
        code="MATH-MINOR", name="數學輔系", academic_year=113,
        total_required_credits=3,
    )
    rule = RequirementRuleRecord.objects.create(
        requirement=requirement, name="輔系必修", code_prefix="MATH", min_credits=3,
    )
    RequirementCourseRecord.objects.create(
        rule=rule, course=math_course, is_required=True,
    )
    student = StudentRecord.objects.create(
        student_id="fix020", name="輔系學生", department="CSIE", grade=3,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=math_course, semester="112-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        credits_earned=3,
    )
    return student, requirement


def _login(client: Client, student: StudentRecord) -> None:
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)


def test_join_recomputes_buckets_from_prior_completions(client):
    student, requirement = _minor_with_completed_course()
    _login(client, student)
    # Before joining, the student has no bucket for MATH.
    assert not StudentCreditBucketRecord.objects.filter(
        student=student, code_prefix="MATH",
    ).exists()

    response = client.post(
        reverse("graduation:identity-join"),
        {"requirement_code": requirement.code},
    )
    assert response.status_code == 302
    # F11: the already-completed 線性代數 accrues into the new MATH bucket
    # immediately, no detour through 修課紀錄.
    bucket = StudentCreditBucketRecord.objects.get(
        student=student, code_prefix="MATH",
    )
    assert bucket.earned_credits == 3


def test_join_is_idempotent_for_buckets(client):
    student, requirement = _minor_with_completed_course()
    _login(client, student)
    client.post(reverse("graduation:identity-join"), {"requirement_code": requirement.code})
    client.post(reverse("graduation:identity-join"), {"requirement_code": requirement.code})
    # Repeated joins must not double the bucket credits.
    bucket = StudentCreditBucketRecord.objects.get(
        student=student, code_prefix="MATH",
    )
    assert bucket.earned_credits == 3


def test_leave_recomputes_buckets_and_drops_departed_identity(client):
    student, requirement = _minor_with_completed_course()
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)
    StudentCreditBucketRecord.objects.create(
        student=student, code_prefix="MATH", earned_credits=3,
    )
    _login(client, student)

    response = client.post(
        reverse("graduation:identity-leave"),
        {"requirement_code": requirement.code},
    )
    assert response.status_code == 302
    # F11: leaving the only identity that keyed the MATH bucket recomputes to
    # an empty snapshot — the stale bucket must not linger.
    assert not StudentCreditBucketRecord.objects.filter(
        student=student, code_prefix="MATH",
    ).exists()


def test_bucket_sync_counts_a_retaken_course_once(client):
    # F10 no-double-count: a course re-taken for grade has two COMPLETED rows
    # for the same 3-credit course. The recomputed bucket must hold 3, not 6,
    # otherwise a re-take could falsely satisfy a 系必修 bucket.
    student, requirement = _minor_with_completed_course()
    # A second COMPLETED row for the SAME 線性代數, a different semester.
    math_course = CourseRecord.objects.get(code="MATH2010")
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=math_course, semester="113-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED, credits_earned=3,
    )
    _login(client, student)

    client.post(
        reverse("graduation:identity-join"),
        {"requirement_code": requirement.code},
    )
    bucket = StudentCreditBucketRecord.objects.get(
        student=student, code_prefix="MATH",
    )
    assert bucket.earned_credits == 3
