"""Skeleton tests for GraduationTracker ABC + DeficitReport."""
import pytest

from domain.core.course import ElectiveCourse, RequiredCourse
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot
from domain.graduation.identity_profile import Major, Program
from domain.graduation.rule_node import CreditRule, RuleGroup
from domain.graduation.tracker import DeficitReport, GraduationTracker, SimpleGraduationTracker
from domain.planner.timetable_version import TimetableVersion


def test_tracker_is_abstract() -> None:
    with pytest.raises(TypeError):
        GraduationTracker()  # type: ignore[abstract]


def test_deficit_report_dataclass_shape() -> None:
    r = DeficitReport(per_identity={"主修": 12, "輔修": 6}, can_graduate=False)
    assert r.per_identity["主修"] == 12
    assert r.can_graduate is False

def test_tracker_reports_deficit_per_identity() -> None:
    major = Major(
        name="主修 · 資工系",
        rules=CreditRule(name="資工", code_prefix="CSIE", required_credits=60),
    )
    program = Program(
        name="學程 · AI",
        rules=CreditRule(name="AI", code_prefix="AI", required_credits=18),
    )
    tracker = SimpleGraduationTracker(
        identities=(major, program),
        taken_credits={"CSIE": 50, "AI": 12},
    )

    report = tracker.evaluate(TimetableVersion(version_id="v1", course_codes=()))

    assert report.per_identity == {
        "主修 · 資工系": 10,
        "學程 · AI": 6,
    }
    assert report.can_graduate is False


# ---------------------------------------------------------------------------
# _credits_from_version — the hypothetical-version branch that drives
# UC-3 / UC-4 / UC-9 "would taking this version graduate me?"
# ---------------------------------------------------------------------------


def _teacher() -> Teacher:
    return Teacher(
        name="林教授",
        email="lin-tracker@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )


def _required(code: str, name: str, credits: int) -> RequiredCourse:
    """Build a RequiredCourse without timeslots — the tracker doesn't
    use slot info, it only reads ``code`` and ``credits``."""
    return RequiredCourse(
        code=code,
        name=name,
        credits=credits,
        timeslots=(TimeSlot(day=1, period=1),),
        prereqs=(),
        teacher=_teacher(),
    )


def _elective(code: str, name: str, credits: int) -> ElectiveCourse:
    return ElectiveCourse(
        code=code,
        name=name,
        credits=credits,
        timeslots=(TimeSlot(day=1, period=2),),
        prereqs=(),
        teacher=_teacher(),
    )


def test_version_credits_lower_the_deficit_when_lookup_provided() -> None:
    """The regression test for the bug agent surfaced: pre-fix
    _credits_from_version returned {} so the version didn't contribute.

    Major requires 60 CSIE credits, student earned 50, takes a version
    with 3 more credits of CSIE → deficit should drop to 7, not stay
    at 10.
    """
    major = Major(
        name="主修",
        rules=CreditRule(name="資工", code_prefix="CSIE", required_credits=60),
    )
    course = _required("CSIE3210", "演算法概論", credits=3)
    tracker = SimpleGraduationTracker(
        identities=(major,),
        taken_credits={"CSIE": 50},
        course_lookup={course.code: course},
    )

    report = tracker.evaluate(
        TimetableVersion(version_id="v-with-csie3210", course_codes=("CSIE3210",)),
    )

    assert report.per_identity["主修"] == 7
    assert report.can_graduate is False  # still short 7


def test_version_credits_sum_not_overwrite_taken_credits() -> None:
    """Pre-fix the merge was ``taken | planned`` which OVERWROTE the
    taken bucket when both contained the same prefix. So 50 + 3 looked
    like 3, deficit 57 instead of 7. Pin the sum semantics."""
    major = Major(
        name="主修",
        rules=CreditRule(name="資工", code_prefix="CSIE", required_credits=60),
    )
    course = _required("CSIE3210", "演算法概論", credits=3)
    tracker = SimpleGraduationTracker(
        identities=(major,),
        taken_credits={"CSIE": 50},
        course_lookup={course.code: course},
    )
    report = tracker.evaluate(
        TimetableVersion(version_id="v", course_codes=("CSIE3210",)),
    )
    # NOT 57 (the pre-fix overwrite-bug answer).
    assert report.per_identity["主修"] == 7


def test_longest_prefix_match_lands_ge_courses_in_ge_bucket() -> None:
    """A course code like "GETW1101" has its own 4-char prefix, but the
    rule bucket is "GE". Longest-prefix-match must find "GE" inside
    the rule tree's prefix set instead of giving up."""
    major = Major(
        name="主修",
        rules=RuleGroup(name="root", children=[
            CreditRule(name="GE", code_prefix="GE", required_credits=14),
        ]),
    )
    course = _elective("GETW1101", "藝術與生活", credits=2)
    tracker = SimpleGraduationTracker(
        identities=(major,),
        taken_credits={"GE": 12},
        course_lookup={course.code: course},
    )
    report = tracker.evaluate(
        TimetableVersion(version_id="v", course_codes=("GETW1101",)),
    )
    # 12 + 2 = 14, requirement met.
    assert report.per_identity["主修"] == 0
    assert report.can_graduate is True


def test_unknown_course_code_in_version_is_silently_skipped() -> None:
    """A version that references a code we don't have in ``course_lookup``
    contributes 0 instead of crashing."""
    major = Major(
        name="主修",
        rules=CreditRule(name="資工", code_prefix="CSIE", required_credits=60),
    )
    tracker = SimpleGraduationTracker(
        identities=(major,),
        taken_credits={"CSIE": 50},
        # course_lookup intentionally empty → version contributes 0.
        course_lookup={},
    )
    report = tracker.evaluate(
        TimetableVersion(version_id="v", course_codes=("CSIE3210",)),
    )
    assert report.per_identity["主修"] == 10


def test_no_course_lookup_preserves_legacy_behavior() -> None:
    """Callers that don't pass course_lookup get the old "version
    contributes 0" behavior — good enough for the UC-6 dashboard view
    which always evaluates ``course_codes=()`` anyway."""
    major = Major(
        name="主修",
        rules=CreditRule(name="資工", code_prefix="CSIE", required_credits=60),
    )
    tracker = SimpleGraduationTracker(
        identities=(major,),
        taken_credits={"CSIE": 50},
    )
    report = tracker.evaluate(
        TimetableVersion(version_id="v", course_codes=("CSIE3210",)),
    )
    # No lookup → version ignored → still short 10.
    assert report.per_identity["主修"] == 10
