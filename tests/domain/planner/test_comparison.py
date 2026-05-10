"""Behavior tests for UC-4 VersionComparison."""
import pytest

from domain.core.course import RequiredCourse
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot
from domain.graduation.tracker import DeficitReport, GraduationTracker
from domain.planner.comparison import (
    VersionComparison,
    build_version_summary,
    compare_versions,
)
from domain.planner.timetable_version import TimetableVersion


class _StubTracker(GraduationTracker):
    """Test double — returns canned DeficitReport per version."""

    def __init__(self, deficits: dict[str, dict[str, int]] | None = None) -> None:
        self.deficits = deficits or {}

    def evaluate(self, version: TimetableVersion) -> DeficitReport:
        per = self.deficits.get(version.version_id, {})
        return DeficitReport(per_identity=per, can_graduate=all(d == 0 for d in per.values()))


def _make_course(
    code: str,
    teacher: Teacher,
    slots: tuple[TimeSlot, ...],
    credits: int = 3,
) -> RequiredCourse:
    return RequiredCourse(
        code=code,
        name=code,
        credits=credits,
        timeslots=slots,
        prereqs=(),
        teacher=teacher,
    )


# build_version_summary
def test_build_summary_total_credits_sums_courses(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_mon_4: TimeSlot,
) -> None:
    a = _make_course("A", teacher, (slot_mon_3,), credits=3)
    b = _make_course("B", teacher, (slot_mon_4,), credits=2)
    version = TimetableVersion(version_id="v1", course_codes=("A", "B"))
    summary = build_version_summary(version, {"A": a, "B": b}, _StubTracker())

    assert summary.total_credits == 5
    assert summary.course_codes == ("A", "B")


def test_build_summary_empty_slot_count(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_tue_3: TimeSlot,
) -> None:
    a = _make_course("A", teacher, (slot_mon_3,))
    b = _make_course("B", teacher, (slot_tue_3,))
    version = TimetableVersion(version_id="v1", course_codes=("A", "B"))
    summary = build_version_summary(version, {"A": a, "B": b}, _StubTracker())

    # 75 total weekly slots - 2 occupied = 73 empty
    assert summary.empty_slot_count == 75 - 2


def test_build_summary_detects_conflict_pairs(
    teacher: Teacher, slot_mon_3: TimeSlot,
) -> None:
    a = _make_course("A", teacher, (slot_mon_3,))
    b = _make_course("B", teacher, (slot_mon_3,))
    version = TimetableVersion(version_id="v1", course_codes=("A", "B"))
    summary = build_version_summary(version, {"A": a, "B": b}, _StubTracker())

    assert summary.conflict_pairs == (("A", "B"),)


def test_build_summary_uses_tracker_for_deficit(
    teacher: Teacher, slot_mon_3: TimeSlot,
) -> None:
    a = _make_course("A", teacher, (slot_mon_3,))
    version = TimetableVersion(version_id="v1", course_codes=("A",))
    tracker = _StubTracker({"v1": {"主修": 12, "輔修": 6}})
    summary = build_version_summary(version, {"A": a}, tracker)

    assert summary.per_identity_deficit == {"主修": 12, "輔修": 6}
    assert summary.can_graduate is False


def test_build_summary_can_graduate_when_no_deficit(
    teacher: Teacher, slot_mon_3: TimeSlot,
) -> None:
    a = _make_course("A", teacher, (slot_mon_3,))
    version = TimetableVersion(version_id="v1", course_codes=("A",))
    tracker = _StubTracker({"v1": {"主修": 0}})
    summary = build_version_summary(version, {"A": a}, tracker)

    assert summary.can_graduate is True


def test_build_summary_raises_on_unknown_code(
    teacher: Teacher, slot_mon_3: TimeSlot,
) -> None:
    a = _make_course("A", teacher, (slot_mon_3,))
    version = TimetableVersion(version_id="v1", course_codes=("A", "MISSING"))

    with pytest.raises(KeyError, match="MISSING"):
        build_version_summary(version, {"A": a}, _StubTracker())


# VersionComparison
def test_comparison_common_courses_intersect(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_mon_4: TimeSlot, slot_tue_3: TimeSlot,
) -> None:
    a = _make_course("A", teacher, (slot_mon_3,))
    b = _make_course("B", teacher, (slot_mon_4,))
    c = _make_course("C", teacher, (slot_tue_3,))
    course_lookup = {"A": a, "B": b, "C": c}

    v1 = TimetableVersion(version_id="v1", course_codes=("A", "B"))
    v2 = TimetableVersion(version_id="v2", course_codes=("A", "C"))
    cmp = compare_versions([v1, v2], course_lookup, _StubTracker())

    assert cmp.common_courses == frozenset({"A"})


def test_comparison_unique_courses_per_version(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_mon_4: TimeSlot, slot_tue_3: TimeSlot,
) -> None:
    a = _make_course("A", teacher, (slot_mon_3,))
    b = _make_course("B", teacher, (slot_mon_4,))
    c = _make_course("C", teacher, (slot_tue_3,))
    course_lookup = {"A": a, "B": b, "C": c}

    v1 = TimetableVersion(version_id="v1", course_codes=("A", "B"))
    v2 = TimetableVersion(version_id="v2", course_codes=("A", "C"))
    cmp = compare_versions([v1, v2], course_lookup, _StubTracker())

    assert cmp.unique_courses_by_version == {
        "v1": frozenset({"B"}),
        "v2": frozenset({"C"}),
    }


def test_comparison_best_for_graduation_picks_smallest_deficit(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_mon_4: TimeSlot,
) -> None:
    a = _make_course("A", teacher, (slot_mon_3,))
    b = _make_course("B", teacher, (slot_mon_4,))
    course_lookup = {"A": a, "B": b}

    v1 = TimetableVersion(version_id="v1", course_codes=("A",))
    v2 = TimetableVersion(version_id="v2", course_codes=("B",))
    tracker = _StubTracker({
        "v1": {"主修": 12},  # total deficit = 12
        "v2": {"主修": 6, "輔修": 2},  # total deficit = 8
    })
    cmp = compare_versions([v1, v2], course_lookup, tracker)

    assert cmp.best_for_graduation == "v2"


def test_comparison_credit_range(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_mon_4: TimeSlot,
) -> None:
    a = _make_course("A", teacher, (slot_mon_3,), credits=2)
    b = _make_course("B", teacher, (slot_mon_4,), credits=4)
    course_lookup = {"A": a, "B": b}

    v1 = TimetableVersion(version_id="v1", course_codes=("A",))
    v2 = TimetableVersion(version_id="v2", course_codes=("A", "B"))
    cmp = compare_versions([v1, v2], course_lookup, _StubTracker())

    assert cmp.credit_range == (2, 6)


def test_empty_comparison_returns_safe_defaults() -> None:
    cmp = VersionComparison(summaries=())
    assert cmp.common_courses == frozenset()
    assert cmp.unique_courses_by_version == {}
    assert cmp.best_for_graduation is None
    assert cmp.credit_range == (0, 0)
