"""Candidate pool groups — stage 1 groundwork (schema field + helpers).

``CandidatePoolRecord.groups`` will eventually replace the ad-hoc string
bucket labels (``"g1"``, ``"g2"``, ...) in ``entries[].bucket`` with a
user-named, user-ordered requirement group. This stage only adds the
storage field and the group-metadata helpers; nothing yet writes group
ids into ``entries`` — see ``apps/planner/candidate_groups.py``.
"""
from __future__ import annotations

import pytest

from apps.core.models import StudentRecord
from apps.planner.candidate_groups import generate_group_id, normalize_groups
from apps.planner.models import CandidatePoolRecord

pytestmark = pytest.mark.django_db


def _student(student_id="grp001") -> StudentRecord:
    return StudentRecord.objects.create(
        student_id=student_id, name="群組學生", department="CSIE", grade=2,
    )


# ---------------------------------------------------------------------------
# CandidatePoolRecord.groups field
# ---------------------------------------------------------------------------


def test_groups_field_defaults_to_empty_list():
    record = CandidatePoolRecord.objects.create(student=_student())
    assert record.groups == []


def test_groups_field_round_trips_through_the_database():
    payload = [{"id": "a1b2c3d4", "name": "必修任選", "order": 0}]
    record = CandidatePoolRecord.objects.create(student=_student(), groups=payload)

    reloaded = CandidatePoolRecord.objects.get(pk=record.pk)
    assert reloaded.groups == payload


# ---------------------------------------------------------------------------
# generate_group_id
# ---------------------------------------------------------------------------


def test_generate_group_id_returns_a_short_string():
    group_id = generate_group_id()
    assert isinstance(group_id, str)
    assert 0 < len(group_id) <= 12


def test_generate_group_id_does_not_repeat_across_many_calls():
    ids = {generate_group_id() for _ in range(200)}
    assert len(ids) == 200


# ---------------------------------------------------------------------------
# normalize_groups
# ---------------------------------------------------------------------------


def test_normalize_groups_returns_empty_list_for_non_list_input():
    assert normalize_groups(None) == []
    assert normalize_groups("not a list") == []


def test_normalize_groups_drops_non_dict_rows():
    raw = ["nope", 123, None, {"id": "g1", "name": "必修", "order": 0}]
    assert normalize_groups(raw) == [{"id": "g1", "name": "必修", "order": 0}]


def test_normalize_groups_drops_rows_with_blank_or_missing_id():
    raw = [
        {"id": "", "name": "沒有 id", "order": 0},
        {"name": "缺 id 欄位", "order": 1},
        {"id": "g1", "name": "有效", "order": 2},
    ]
    assert normalize_groups(raw) == [{"id": "g1", "name": "有效", "order": 2}]


def test_normalize_groups_keeps_first_occurrence_of_a_duplicate_id():
    raw = [
        {"id": "g1", "name": "第一次", "order": 0},
        {"id": "g1", "name": "重複", "order": 1},
    ]
    assert normalize_groups(raw) == [{"id": "g1", "name": "第一次", "order": 0}]


def test_normalize_groups_sorts_by_order():
    raw = [
        {"id": "g3", "name": "third", "order": 2},
        {"id": "g1", "name": "first", "order": 0},
        {"id": "g2", "name": "second", "order": 1},
    ]
    result = normalize_groups(raw)
    assert [g["id"] for g in result] == ["g1", "g2", "g3"]


def test_normalize_groups_sort_is_stable_for_ties():
    raw = [
        {"id": "g1", "name": "first-at-zero", "order": 0},
        {"id": "g2", "name": "second-at-zero", "order": 0},
    ]
    result = normalize_groups(raw)
    assert [g["id"] for g in result] == ["g1", "g2"]
