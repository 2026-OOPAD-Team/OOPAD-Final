"""Tests for TimetableMemento + TimetableVersion."""
import dataclasses

import pytest

from domain.planner.memento import TimetableMemento
from domain.planner.timetable_version import TimetableVersion


def test_version_is_immutable_snapshot() -> None:
    v = TimetableVersion(version_id="v1", course_codes=("CSIE2030",))
    # frozen dataclass — should not allow mutation
    with pytest.raises(dataclasses.FrozenInstanceError):
        v.version_id = "v2"  # type: ignore[misc]


def test_memento_captures_version_set() -> None:
    versions = [TimetableVersion("v1", ("A",)), TimetableVersion("v2", ("B",))]
    m = TimetableMemento(versions=tuple(versions), active_version_id="v1")
    assert m.active_version_id == "v1"
    assert len(m.versions) == 2


def test_memento_lookup_active_version() -> None:
    versions = [TimetableVersion("v1", ("A",)), TimetableVersion("v2", ("B",))]
    m = TimetableMemento(versions=tuple(versions), active_version_id="v2")
    assert m.get_active().course_codes == ("B",)
