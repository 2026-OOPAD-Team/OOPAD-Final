import pytest

from domain.graduation.feasibility import (
    GraduationFeasibilityChecker,
    GraduationPlan,
    RequiredCoursePlan,
    _next_semester,
)


def test_feasibility_passes_when_required_courses_completed_or_planned() -> None:
    plan = GraduationPlan(
        target_semester="113-1",
        completed_course_codes=("CSIE2030",),
        planned_course_semesters={"CSIE3170": "113-1"},
        required_courses=(
            RequiredCoursePlan(
                code="CSIE2030",
                name="資料結構",
                identity_name="主修 · 資工系",
            ),
            RequiredCoursePlan(
                code="CSIE3170",
                name="機器學習",
                identity_name="學程 · AI",
            ),
        ),
        course_offering_semesters={"CSIE3170": ("113-1",)},
        identity_credit_deficits={},
    )

    report = GraduationFeasibilityChecker().check(plan)

    assert report.feasible is True
    assert report.risks == ()
    assert report.earliest_graduation_semester == "113-1"


def test_feasibility_reports_missing_required_course() -> None:
    plan = GraduationPlan(
        target_semester="113-1",
        completed_course_codes=(),
        planned_course_semesters={},
        required_courses=(
            RequiredCoursePlan(
                code="CSIE3170",
                name="機器學習",
                identity_name="學程 · AI",
            ),
        ),
        course_offering_semesters={"CSIE3170": ("113-1",)},
        identity_credit_deficits={},
    )

    report = GraduationFeasibilityChecker().check(plan)

    assert report.feasible is False
    assert len(report.risks) == 1
    assert report.risks[0].course_code == "CSIE3170"
    assert "尚未排入" in report.risks[0].reason


def test_feasibility_reports_unmet_prerequisite_before_planned_course() -> None:
    plan = GraduationPlan(
        target_semester="113-1",
        completed_course_codes=(),
        planned_course_semesters={
            "CSIE3170": "113-1",
            "CSIE2030": "113-1",
        },
        required_courses=(
            RequiredCoursePlan(
                code="CSIE3170",
                name="機器學習",
                identity_name="學程 · AI",
                prereq_codes=("CSIE2030",),
            ),
        ),
        course_offering_semesters={"CSIE3170": ("113-1",)},
        identity_credit_deficits={},
    )

    report = GraduationFeasibilityChecker().check(plan)

    assert report.feasible is False
    assert len(report.risks) == 1
    assert "先修課 CSIE2030" in report.risks[0].reason


def test_feasibility_reports_course_planned_after_target() -> None:
    plan = GraduationPlan(
        target_semester="113-1",
        completed_course_codes=(),
        planned_course_semesters={"CSIE3170": "113-2"},
        required_courses=(
            RequiredCoursePlan(
                code="CSIE3170",
                name="機器學習",
                identity_name="學程 · AI",
            ),
        ),
        course_offering_semesters={"CSIE3170": ("113-2",)},
        identity_credit_deficits={},
    )

    report = GraduationFeasibilityChecker().check(plan)

    assert report.feasible is False
    assert "目標畢業學期之後" in report.risks[0].reason


def test_feasibility_reports_identity_credit_deficit() -> None:
    plan = GraduationPlan(
        target_semester="113-1",
        completed_course_codes=(),
        planned_course_semesters={},
        required_courses=(),
        course_offering_semesters={},
        identity_credit_deficits={"主修 · 資工系": 18},
    )

    report = GraduationFeasibilityChecker().check(plan)

    assert report.feasible is False
    assert report.risks == ()
    assert report.credit_deficits == {"主修 · 資工系": 18}


def test_feasibility_blocks_when_total_credits_short_despite_full_buckets() -> None:
    # F10: every rule bucket is satisfied (no bucket deficit) and the single
    # required course is done, but the graduation minimum (含自由選修) of 128
    # is not yet met — 122 completed. The plan must be infeasible and report
    # the 6-credit free-elective / 總學分 shortfall, WITHOUT double-counting
    # any bucket gap.
    plan = GraduationPlan(
        target_semester="114-2",
        completed_course_codes=("CSU0001",),
        planned_course_semesters={},
        required_courses=(
            RequiredCoursePlan(
                code="CSU0001",
                name="程式設計（一）",
                identity_name="主修 · 資工系",
            ),
        ),
        course_offering_semesters={"CSU0001": ("113-1",)},
        identity_credit_deficits={"主修 · 資工系": 0},
        total_required_credits=128,
        total_completed_credits=122,
    )

    report = GraduationFeasibilityChecker().check(plan)

    assert report.feasible is False
    assert report.risks == ()
    assert report.credit_deficits == {}
    assert report.total_credit_deficit == 6


def test_total_credit_deficit_does_not_double_count_bucket_gap() -> None:
    # A 6-credit program whose only bucket is 3 short and the student has
    # completed exactly those 3 credits: the total gap (6−3) equals the
    # bucket gap, so no SEPARATE total-credit shortfall must be reported.
    plan = GraduationPlan(
        target_semester="113-1",
        completed_course_codes=(),
        planned_course_semesters={},
        required_courses=(),
        course_offering_semesters={},
        identity_credit_deficits={"AI 學程": 3},
        total_required_credits=6,
        total_completed_credits=3,
    )

    report = GraduationFeasibilityChecker().check(plan)

    assert report.feasible is False
    assert report.credit_deficits == {"AI 學程": 3}
    assert report.total_credit_deficit == 0


def test_next_semester_cycles_through_summer() -> None:
    """1 → 2 → 3 (暑修) → next-year-1."""
    assert _next_semester("113-1") == "113-2"
    assert _next_semester("113-2") == "113-3"
    assert _next_semester("113-3") == "114-1"


def test_next_semester_rejects_unknown_term() -> None:
    with pytest.raises(ValueError, match="unknown term"):
        _next_semester("113-9")
