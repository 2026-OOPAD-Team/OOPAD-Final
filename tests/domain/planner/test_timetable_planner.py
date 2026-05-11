"""Behavior tests for TimetablePlanner.

UC-3: add_candidate / remove_candidate / generate_combinations / save_version
UC-5: undo / redo

Owner: 黃以謙
"""
import pytest

from domain.core.course import RequiredCourse
from domain.core.student import Student
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot
from domain.graduation.tracker import DeficitReport, GraduationTracker
from domain.planner.timetable_planner import (
    MAX_CANDIDATES_PER_SLOT,
    TimetablePlanner,
)
from domain.planner.timetable_version import TimetableVersion


class _NoOpTracker(GraduationTracker):
    def evaluate(self, version: TimetableVersion) -> DeficitReport:
        return DeficitReport(per_identity={}, can_graduate=True)


def _make_student() -> Student:
    return Student(student_id="s1", name="Test", department="CSIE", grade=2)


def _make_planner() -> TimetablePlanner:
    return TimetablePlanner(_make_student(), _NoOpTracker())


def _make_course(code: str, slots: tuple[TimeSlot, ...], teacher: Teacher) -> RequiredCourse:
    return RequiredCourse(
        code=code,
        name=code,
        credits=3,
        timeslots=slots,
        prereqs=(),
        teacher=teacher,
    )


# ---------------------------------------------------------------------------
# UC-3: generate_combinations
# ---------------------------------------------------------------------------


def test_generate_combinations_empty_returns_one_empty_version() -> None:
    planner = _make_planner()
    versions = planner.generate_combinations()
    # No candidates -> 1 empty product (= no courses chosen) -> 1 version
    assert len(versions) == 1
    assert versions[0].course_codes == ()


def test_generate_combinations_no_conflicts_returns_full_cartesian(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_mon_4: TimeSlot, slot_tue_3: TimeSlot
) -> None:
    planner = _make_planner()
    a = _make_course("A", (slot_mon_3,), teacher)
    b = _make_course("B", (slot_mon_4,), teacher)
    c = _make_course("C", (slot_tue_3,), teacher)
    planner._candidates = {"s1": [a, b], "s2": [c]}
    versions = planner.generate_combinations()
    # 3 choices for s1 (None/A/B) x 2 choices for s2 (None/C) = 6 versions
    assert len(versions) == 6


def test_generate_combinations_filters_conflicts(
    teacher: Teacher, slot_mon_3: TimeSlot
) -> None:
    planner = _make_planner()
    a = _make_course("A", (slot_mon_3,), teacher)
    b = _make_course("B", (slot_mon_3,), teacher)  # same slot -- conflicts with A
    planner._candidates = {"s1": [a], "s2": [b]}
    versions = planner.generate_combinations()
    # (A,B) conflicts; (A,None), (None,B), (None,None) ok = 3 versions
    assert len(versions) == 3


def test_generate_combinations_includes_enrolled_courses(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_tue_3: TimeSlot
) -> None:
    student = _make_student()
    enrolled = _make_course("ENROLL", (slot_mon_3,), teacher)
    student.enroll(enrolled)
    planner = TimetablePlanner(student, _NoOpTracker())
    candidate = _make_course("CAND", (slot_tue_3,), teacher)
    planner._candidates = {"s1": [candidate]}
    versions = planner.generate_combinations()
    # 2 versions: with candidate and without; both include enrolled
    assert all("ENROLL" in v.course_codes for v in versions)


def test_generate_combinations_enrolled_course_conflicts_candidate(
    teacher: Teacher, slot_mon_3: TimeSlot
) -> None:
    student = _make_student()
    enrolled = _make_course("ENROLL", (slot_mon_3,), teacher)
    student.enroll(enrolled)
    planner = TimetablePlanner(student, _NoOpTracker())
    # Candidate conflicts with the already-enrolled course
    conflicting = _make_course("CONF", (slot_mon_3,), teacher)
    planner._candidates = {"s1": [conflicting]}
    versions = planner.generate_combinations()
    # Only (None,) is valid -- the pick with conflicting is filtered out
    assert len(versions) == 1
    assert "CONF" not in versions[0].course_codes


def test_generate_combinations_version_ids_are_sequential(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_mon_4: TimeSlot
) -> None:
    planner = _make_planner()
    a = _make_course("A", (slot_mon_3,), teacher)
    b = _make_course("B", (slot_mon_4,), teacher)
    planner._candidates = {"s1": [a, b]}
    versions = planner.generate_combinations()
    # 3 versions: None, A, B
    ids = [v.version_id for v in versions]
    assert ids == ["v1", "v2", "v3"]


# ---------------------------------------------------------------------------
# UC-3: add_candidate / remove_candidate
# ---------------------------------------------------------------------------


def test_add_candidate_creates_bucket(
    teacher: Teacher, slot_mon_3: TimeSlot,
) -> None:
    planner = _make_planner()
    a = _make_course("A", (slot_mon_3,), teacher)
    planner.add_candidate("mon3", a)
    assert planner._candidates == {"mon3": [a]}


def test_add_candidate_appends_to_existing_bucket(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_mon_4: TimeSlot,
) -> None:
    planner = _make_planner()
    a = _make_course("A", (slot_mon_3,), teacher)
    b = _make_course("B", (slot_mon_4,), teacher)
    planner.add_candidate("mon3", a)
    planner.add_candidate("mon3", b)
    assert planner._candidates["mon3"] == [a, b]


def test_add_candidate_is_idempotent(
    teacher: Teacher, slot_mon_3: TimeSlot,
) -> None:
    planner = _make_planner()
    a = _make_course("A", (slot_mon_3,), teacher)
    planner.add_candidate("mon3", a)
    planner.add_candidate("mon3", a)  # Same course again — no-op.
    assert planner._candidates["mon3"] == [a]
    # And no extra memento got pushed for the duplicate add.
    assert len(planner._undo_stack) == 1


def test_add_candidate_enforces_nfr3_cap(
    teacher: Teacher, slot_mon_3: TimeSlot,
) -> None:
    planner = _make_planner()
    for i in range(MAX_CANDIDATES_PER_SLOT):
        planner.add_candidate(
            "mon3", _make_course(f"C{i}", (slot_mon_3,), teacher),
        )
    overflow = _make_course("OVERFLOW", (slot_mon_3,), teacher)
    with pytest.raises(ValueError, match="NFR-3"):
        planner.add_candidate("mon3", overflow)


def test_add_candidate_pushes_memento_for_undo(
    teacher: Teacher, slot_mon_3: TimeSlot,
) -> None:
    planner = _make_planner()
    a = _make_course("A", (slot_mon_3,), teacher)
    planner.add_candidate("mon3", a)
    # The pre-add snapshot should have empty _versions on the undo stack.
    assert len(planner._undo_stack) == 1
    assert planner._undo_stack[0].versions == ()


def test_add_candidate_clears_redo_stack(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_mon_4: TimeSlot,
) -> None:
    """A new mutation must invalidate any pending redo history."""
    planner = _make_planner()
    a = _make_course("A", (slot_mon_3,), teacher)
    b = _make_course("B", (slot_mon_4,), teacher)
    # Stage a fake redo entry to verify it gets cleared.
    planner._redo_stack.append(planner._capture_memento())
    planner.add_candidate("mon3", a)
    assert planner._redo_stack == []
    planner.add_candidate("mon4", b)
    assert planner._redo_stack == []


def test_remove_candidate_drops_course(
    teacher: Teacher, slot_mon_3: TimeSlot,
) -> None:
    planner = _make_planner()
    a = _make_course("A", (slot_mon_3,), teacher)
    b = _make_course("B", (slot_mon_3,), teacher)
    planner._candidates = {"mon3": [a, b]}
    planner.remove_candidate("mon3", a)
    assert planner._candidates == {"mon3": [b]}


def test_remove_candidate_prunes_empty_bucket(
    teacher: Teacher, slot_mon_3: TimeSlot,
) -> None:
    planner = _make_planner()
    a = _make_course("A", (slot_mon_3,), teacher)
    planner._candidates = {"mon3": [a]}
    planner.remove_candidate("mon3", a)
    # Empty buckets should be pruned so generate_combinations doesn't waste
    # a product axis on them.
    assert "mon3" not in planner._candidates


def test_remove_candidate_idempotent_when_missing(
    teacher: Teacher, slot_mon_3: TimeSlot,
) -> None:
    planner = _make_planner()
    a = _make_course("A", (slot_mon_3,), teacher)
    planner.remove_candidate("mon3", a)  # Bucket doesn't exist.
    assert planner._candidates == {}
    assert planner._undo_stack == []  # No memento for no-op.


# ---------------------------------------------------------------------------
# UC-3: save_version
# ---------------------------------------------------------------------------


def test_save_version_appends_and_marks_active() -> None:
    planner = _make_planner()
    v = TimetableVersion(version_id="v1", course_codes=("A",))
    planner.save_version(v)
    assert planner._versions == [v]
    assert planner._active_version_id == "v1"


def test_save_version_replaces_existing_id() -> None:
    """Re-saving with the same id overwrites instead of duplicating."""
    planner = _make_planner()
    v1_old = TimetableVersion(version_id="v1", course_codes=("A",))
    v1_new = TimetableVersion(version_id="v1", course_codes=("A", "B"))
    planner.save_version(v1_old)
    planner.save_version(v1_new)
    assert planner._versions == [v1_new]
    assert planner._active_version_id == "v1"


def test_save_version_pushes_memento_for_undo() -> None:
    planner = _make_planner()
    v = TimetableVersion(version_id="v1", course_codes=())
    planner.save_version(v)
    # Pre-save snapshot is on the undo stack and has no versions.
    assert len(planner._undo_stack) == 1
    assert planner._undo_stack[0].versions == ()


def test_save_version_clears_redo_stack() -> None:
    planner = _make_planner()
    planner._redo_stack.append(planner._capture_memento())
    planner.save_version(
        TimetableVersion(version_id="v1", course_codes=()),
    )
    assert planner._redo_stack == []


def test_undo_after_two_saves_restores_first_version() -> None:
    """End-to-end: save v1 -> save v2 -> undo() -> back to v1 active."""
    planner = _make_planner()
    v1 = TimetableVersion(version_id="v1", course_codes=("A",))
    v2 = TimetableVersion(version_id="v2", course_codes=("A", "B"))
    planner.save_version(v1)
    planner.save_version(v2)
    restored = planner.undo()
    assert restored.version_id == "v1"
    assert planner._versions == [v1]
    assert planner._active_version_id == "v1"


# ---------------------------------------------------------------------------
# UC-5: undo / redo
# ---------------------------------------------------------------------------


def test_undo_empty_stack_raises() -> None:
    planner = _make_planner()
    with pytest.raises(IndexError):
        planner.undo()


def test_redo_empty_stack_raises() -> None:
    planner = _make_planner()
    with pytest.raises(IndexError):
        planner.redo()


def test_undo_restores_previous_state() -> None:
    planner = _make_planner()
    v1 = TimetableVersion(version_id="v1", course_codes=("A",))
    v2 = TimetableVersion(version_id="v2", course_codes=("A", "B"))

    # Simulate save_version: capture memento before mutating
    planner._versions = [v1]
    planner._active_version_id = "v1"
    planner._undo_stack.append(planner._capture_memento())
    planner._versions = [v1, v2]
    planner._active_version_id = "v2"

    restored = planner.undo()
    assert restored.version_id == "v1"
    assert planner._active_version_id == "v1"
    assert planner._versions == [v1]


def test_redo_after_undo_round_trip() -> None:
    planner = _make_planner()
    v1 = TimetableVersion(version_id="v1", course_codes=("A",))
    v2 = TimetableVersion(version_id="v2", course_codes=("A", "B"))

    planner._versions = [v1]
    planner._active_version_id = "v1"
    planner._undo_stack.append(planner._capture_memento())
    planner._versions = [v1, v2]
    planner._active_version_id = "v2"

    planner.undo()
    redone = planner.redo()
    assert redone.version_id == "v2"
    assert planner._active_version_id == "v2"
    assert planner._versions == [v1, v2]


def test_undo_pushes_current_state_to_redo_stack() -> None:
    planner = _make_planner()
    v1 = TimetableVersion(version_id="v1", course_codes=("A",))
    v2 = TimetableVersion(version_id="v2", course_codes=("B",))

    planner._versions = [v1]
    planner._active_version_id = "v1"
    planner._undo_stack.append(planner._capture_memento())
    planner._versions = [v1, v2]
    planner._active_version_id = "v2"

    planner.undo()
    # redo stack should now hold the v2 state
    assert len(planner._redo_stack) == 1
    assert planner._redo_stack[-1].active_version_id == "v2"


def test_redo_pushes_current_state_to_undo_stack() -> None:
    planner = _make_planner()
    v1 = TimetableVersion(version_id="v1", course_codes=("A",))
    v2 = TimetableVersion(version_id="v2", course_codes=("B",))

    planner._versions = [v1]
    planner._active_version_id = "v1"
    planner._undo_stack.append(planner._capture_memento())
    planner._versions = [v1, v2]
    planner._active_version_id = "v2"

    planner.undo()
    # undo stack is now empty; redo stack has v2 state
    assert len(planner._undo_stack) == 0
    planner.redo()
    # after redo the v1 state should be pushed back to undo stack
    assert len(planner._undo_stack) == 1
    assert planner._undo_stack[-1].active_version_id == "v1"
