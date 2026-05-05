"""Skeleton tests for GraduationTracker ABC + DeficitReport."""
import pytest

from domain.graduation.identity_profile import Major, Program
from domain.graduation.rule_node import CreditRule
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
