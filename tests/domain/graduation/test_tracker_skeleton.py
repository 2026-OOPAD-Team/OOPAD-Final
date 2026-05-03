"""Skeleton tests for GraduationTracker ABC + DeficitReport."""
import pytest

from domain.graduation.tracker import DeficitReport, GraduationTracker


def test_tracker_is_abstract() -> None:
    with pytest.raises(TypeError):
        GraduationTracker()  # type: ignore[abstract]


def test_deficit_report_dataclass_shape() -> None:
    r = DeficitReport(per_identity={"主修": 12, "輔修": 6}, can_graduate=False)
    assert r.per_identity["主修"] == 12
    assert r.can_graduate is False
