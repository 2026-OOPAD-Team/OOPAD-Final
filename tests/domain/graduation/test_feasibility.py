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


def test_next_semester_cycles_through_summer() -> None:
    """1 → 2 → 3 (暑修) → next-year-1."""
    assert _next_semester("113-1") == "113-2"
    assert _next_semester("113-2") == "113-3"
    assert _next_semester("113-3") == "114-1"


def test_next_semester_rejects_unknown_term() -> None:
    with pytest.raises(ValueError, match="unknown term"):
        _next_semester("113-9")
