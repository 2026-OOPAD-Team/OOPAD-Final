"""Stage 2b data migration — legacy bucket labels → named groups.

Migration ``planner.0005_migrate_buckets_to_named_groups`` rewrites each
``CandidatePoolRecord`` so every distinct course code owns its own
group (fresh short id, blank name, first-appearance ``order``) and each
surviving ``entries[].bucket`` references that group's id. This matches
the stage-2a add behavior (one course per group, idempotent by code).

The tests drive the real ``MigrationExecutor``: migrate down to 0004,
build old-shaped rows through the historical model, migrate up to 0005,
and assert on the reloaded rows. ``transaction=True`` is required because
the executor runs its own transactions and touches the migration state.
"""
from __future__ import annotations

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

pytestmark = pytest.mark.django_db(transaction=True)

APP = "planner"
MIGRATE_FROM = [(APP, "0004_candidatepoolrecord_groups")]
MIGRATE_TO = [(APP, "0005_migrate_buckets_to_named_groups")]


# ---------------------------------------------------------------------------
# executor helpers
# ---------------------------------------------------------------------------


def _state_apps(targets):
    """Historical app registry at the given migration targets."""
    return MigrationExecutor(connection).loader.project_state(targets).apps


def _migrate(targets):
    """Apply migrations to reach ``targets`` with a fresh executor."""
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)


def _make_record(state_apps, student_id, entries, groups=None):
    StudentRecord = state_apps.get_model("core", "StudentRecord")
    CandidatePoolRecord = state_apps.get_model("planner", "CandidatePoolRecord")
    student = StudentRecord.objects.create(
        student_id=student_id, name="遷移學生", department="CSIE", grade=2,
    )
    return CandidatePoolRecord.objects.create(
        student=student, entries=entries, groups=groups or [],
    )


def _run_forward(record_specs):
    """Seed rows at 0004, migrate up to 0005, return reloaded rows.

    ``record_specs`` is a list of ``(student_id, entries, groups)``.
    Returns ``{student_id: reloaded CandidatePoolRecord}`` at 0005 state.
    """
    _migrate(MIGRATE_FROM)
    old_apps = _state_apps(MIGRATE_FROM)
    for student_id, entries, groups in record_specs:
        _make_record(old_apps, student_id, entries, groups)

    _migrate(MIGRATE_TO)
    new_apps = _state_apps(MIGRATE_TO)
    CandidatePoolRecord = new_apps.get_model("planner", "CandidatePoolRecord")
    return {
        r.student.student_id: r
        for r in CandidatePoolRecord.objects.select_related("student").all()
    }


@pytest.fixture(autouse=True)
def _restore_latest_after_test():
    """Leave the schema at the latest migration for the next test file."""
    yield
    _migrate(MIGRATE_TO)


def _assert_buckets_reference_groups(record):
    """Every entry bucket resolves to a real group id; ids are unique."""
    group_ids = [g["id"] for g in record.groups]
    assert len(group_ids) == len(set(group_ids)), "group ids must be unique"
    for entry in record.entries:
        assert entry["bucket"] in group_ids, (
            f"orphan bucket {entry['bucket']!r} has no group"
        )


# ---------------------------------------------------------------------------
# forward migration
# ---------------------------------------------------------------------------


def test_g1_multi_course_record_splits_into_one_group_per_course():
    records = _run_forward([(
        "mig-multi",
        [
            {"bucket": "g1", "code": "CSU0001"},
            {"bucket": "g1", "code": "CSU0002"},
            {"bucket": "g1", "code": "CSU0003"},
        ],
        [],
    )])
    record = records["mig-multi"]

    assert [e["code"] for e in record.entries] == ["CSU0001", "CSU0002", "CSU0003"]
    # One group per course, blank name, order 0..N in first-appearance order.
    assert [g["order"] for g in record.groups] == [0, 1, 2]
    assert all(g["name"] == "" for g in record.groups)
    assert len({e["bucket"] for e in record.entries}) == 3
    _assert_buckets_reference_groups(record)


def test_same_code_in_multiple_buckets_merges_into_one_group():
    records = _run_forward([(
        "mig-dup",
        [
            {"bucket": "g1", "code": "CSU0010"},
            {"bucket": "g2", "code": "CSU0010"},  # duplicate code, dropped
            {"bucket": "g2", "code": "CSU0020"},
        ],
        [],
    )])
    record = records["mig-dup"]

    # The repeated code collapses to its first occurrence.
    assert [e["code"] for e in record.entries] == ["CSU0010", "CSU0020"]
    assert [g["order"] for g in record.groups] == [0, 1]
    assert len(record.groups) == 2
    _assert_buckets_reference_groups(record)


def test_empty_record_is_left_untouched():
    records = _run_forward([("mig-empty", [], [])])
    record = records["mig-empty"]

    assert record.entries == []
    assert record.groups == []


def test_legacy_suggestion_buckets_convert_like_g1():
    records = _run_forward([(
        "mig-suggest",
        [
            {"bucket": "建議1", "code": "CSU0100"},
            {"bucket": "建議2", "code": "CSU0200"},
        ],
        [],
    )])
    record = records["mig-suggest"]

    assert [e["code"] for e in record.entries] == ["CSU0100", "CSU0200"]
    assert [g["order"] for g in record.groups] == [0, 1]
    # Buckets are rewritten off the legacy "建議N" labels onto group ids.
    assert all(e["bucket"] not in {"建議1", "建議2"} for e in record.entries)
    _assert_buckets_reference_groups(record)


def test_no_course_code_is_lost_across_a_mixed_batch():
    records = _run_forward([(
        "mig-mixed",
        [
            {"bucket": "g1", "code": "AAA1111"},
            {"bucket": "g1", "code": "BBB2222"},
            {"bucket": "g1", "code": "AAA1111"},  # duplicate, dropped
            {"bucket": "g1", "code": "CCC3333"},
        ],
        [],
    )])
    record = records["mig-mixed"]

    assert {e["code"] for e in record.entries} == {"AAA1111", "BBB2222", "CCC3333"}
    _assert_buckets_reference_groups(record)


def test_group_ids_are_short_enough_for_postgres():
    records = _run_forward([(
        "mig-short",
        [{"bucket": "g1", "code": f"CODE{i:04d}"} for i in range(5)],
        [],
    )])
    record = records["mig-short"]

    for group in record.groups:
        assert 0 < len(group["id"]) <= 12, f"group id too long: {group['id']!r}"


# ---------------------------------------------------------------------------
# reverse migration
# ---------------------------------------------------------------------------


def test_reverse_restores_g1_buckets_and_clears_groups():
    # Forward first so 0005 is applied, then reverse to 0004.
    _run_forward([(
        "mig-reverse",
        [
            {"bucket": "g1", "code": "REV0001"},
            {"bucket": "g1", "code": "REV0002"},
        ],
        [],
    )])

    _migrate(MIGRATE_FROM)
    old_apps = _state_apps(MIGRATE_FROM)
    CandidatePoolRecord = old_apps.get_model("planner", "CandidatePoolRecord")
    record = CandidatePoolRecord.objects.select_related("student").get(
        student__student_id="mig-reverse",
    )

    assert record.groups == []
    assert [e["code"] for e in record.entries] == ["REV0001", "REV0002"]
    assert all(e["bucket"] == "g1" for e in record.entries)
