"""Candidate group CRUD endpoints — stage 3 of the bucket→named-group work.

Stage 2a made every added course land in its own opaque group. Stage 3
adds the user-facing group operations: create an (allowed-empty) group,
rename a group, delete a group (splitting its courses back into singleton
groups), and move a course between groups. The move endpoint also carries
the F25 write-side cap: a group may hold at most
``MAX_CANDIDATES_PER_SLOT`` (5) courses, enforced when writing, with
user-visible feedback instead of a silent drop.

Every endpoint keeps the same invariants stage 2a established:
- every ``entries[].bucket`` equals some ``groups[].id``
- each course sits in exactly one group
and the same IDOR / JSON-vs-form contract as the add / remove endpoints.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.planner.models import CandidatePoolRecord
from domain.planner.timetable_planner import MAX_CANDIDATES_PER_SLOT

pytestmark = pytest.mark.django_db

CREATE_URL = "/planner/candidates/group/create/"
RENAME_URL = "/planner/candidates/group/rename/"
DELETE_URL = "/planner/candidates/group/delete/"
MOVE_URL = "/planner/candidates/group/move/"
ADD_URL = "/planner/candidates/add/"
REMOVE_URL = "/planner/candidates/remove/"
JSON_ACCEPT = {"Accept": "application/json"}


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授", email="grp@example.edu", department="CSIE", title="教授",
    )


def _course(teacher, code, name, timeslots) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=name, credits=3, teacher=teacher,
        category="elective", timeslots=timeslots, capacity=40,
    )


def _student_logged_in(client: Client) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="gc001", name="組別學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def _record(student: StudentRecord) -> CandidatePoolRecord | None:
    return CandidatePoolRecord.objects.filter(student=student).first()


def _entries(student: StudentRecord) -> list[dict]:
    record = _record(student)
    return list(record.entries) if record else []


def _groups(student: StudentRecord) -> list[dict]:
    record = _record(student)
    return list(record.groups) if record else []


def _seed_record(student: StudentRecord, entries: list[dict],
                 groups: list[dict]) -> None:
    CandidatePoolRecord.objects.update_or_create(
        student=student, defaults={"entries": entries, "groups": groups},
    )


def _assert_invariants(student: StudentRecord) -> None:
    """Every entry.bucket points at a live group; each course in one group."""
    entries = _entries(student)
    groups = _groups(student)
    group_ids = {g["id"] for g in groups}
    for entry in entries:
        assert entry["bucket"] in group_ids, (
            f"entry {entry} points at a missing group"
        )
    codes = [e["code"] for e in entries]
    assert len(codes) == len(set(codes)), "a course appears in two groups"


# ---------------------------------------------------------------------------
# create
# ---------------------------------------------------------------------------


def test_create_group_form_appends_ordered_empty_group(client) -> None:
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})  # order 0

    response = client.post(CREATE_URL, {"name": "第二志願"})
    assert response.status_code == 302
    assert "group_created" in response["Location"]

    groups = _groups(student)
    assert len(groups) == 2
    new_group = next(g for g in groups if g["name"] == "第二志願")
    assert new_group["order"] == 1
    assert new_group["id"] not in ("", "g1")
    # An empty group is allowed and carries no entries.
    assert all(e["bucket"] != new_group["id"] for e in _entries(student))
    _assert_invariants(student)


def test_create_group_json_returns_new_group(client) -> None:
    student = _student_logged_in(client)
    response = client.post(
        CREATE_URL, {"name": "必修任選"}, headers=JSON_ACCEPT,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["group"]["name"] == "必修任選"
    assert body["group"]["order"] == 0
    assert body["group"]["id"]
    # The new empty group appears in the full groups list even though it
    # carries no codes yet (so it is invisible in buckets).
    assert any(g["id"] == body["group"]["id"] for g in body["groups"])
    assert body["buckets"] == []


def test_create_group_allows_blank_name(client) -> None:
    student = _student_logged_in(client)
    response = client.post(CREATE_URL, {}, headers=JSON_ACCEPT)
    assert response.status_code == 200
    body = response.json()
    assert body["group"]["name"] == ""
    assert len(_groups(student)) == 1


# ---------------------------------------------------------------------------
# rename
# ---------------------------------------------------------------------------


def test_rename_group_changes_name(client) -> None:
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    gid = _groups(student)[0]["id"]

    response = client.post(RENAME_URL, {"group_id": gid, "name": "藝術類"})
    assert response.status_code == 302
    assert "group_renamed" in response["Location"]
    assert _groups(student)[0]["name"] == "藝術類"
    _assert_invariants(student)


def test_rename_json_returns_groups(client) -> None:
    student = _student_logged_in(client)
    client.post(CREATE_URL, {"name": "舊名"}, headers=JSON_ACCEPT)
    gid = _groups(student)[0]["id"]

    response = client.post(
        RENAME_URL, {"group_id": gid, "name": "新名"}, headers=JSON_ACCEPT,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    renamed = next(g for g in body["groups"] if g["id"] == gid)
    assert renamed["name"] == "新名"


def test_rename_can_clear_name(client) -> None:
    student = _student_logged_in(client)
    client.post(CREATE_URL, {"name": "有名字"}, headers=JSON_ACCEPT)
    gid = _groups(student)[0]["id"]
    client.post(RENAME_URL, {"group_id": gid, "name": ""}, headers=JSON_ACCEPT)
    assert _groups(student)[0]["name"] == ""


def test_rename_unknown_group_id_form_error_not_500(client) -> None:
    student = _student_logged_in(client)
    response = client.post(RENAME_URL, {"group_id": "deadbeef", "name": "X"})
    assert response.status_code == 302
    assert "candidate_error=" in response["Location"]


def test_rename_unknown_group_id_json_404(client) -> None:
    student = _student_logged_in(client)
    response = client.post(
        RENAME_URL, {"group_id": "deadbeef", "name": "X"}, headers=JSON_ACCEPT,
    )
    assert response.status_code == 404
    body = response.json()
    assert body["ok"] is False
    assert "deadbeef" in body["error"]


def test_rename_missing_group_id_rejected(client) -> None:
    student = _student_logged_in(client)
    response = client.post(
        RENAME_URL, {"name": "X"}, headers=JSON_ACCEPT,
    )
    assert response.status_code == 400
    assert response.json()["ok"] is False


# ---------------------------------------------------------------------------
# delete
# ---------------------------------------------------------------------------


def test_delete_group_splits_courses_into_singleton_groups(client) -> None:
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI1002", "音樂導論", [{"day": 4, "period": 8}])
    student = _student_logged_in(client)
    _seed_record(
        student,
        entries=[
            {"bucket": "grpA", "code": "GEAI1001"},
            {"bucket": "grpA", "code": "GEAI1002"},
        ],
        groups=[{"id": "grpA", "name": "合併組", "order": 0}],
    )

    response = client.post(DELETE_URL, {"group_id": "grpA"})
    assert response.status_code == 302
    assert "group_deleted" in response["Location"]

    # Original group gone; both courses preserved, each in its own new group.
    groups = _groups(student)
    assert "grpA" not in {g["id"] for g in groups}
    assert len(groups) == 2
    entries = _entries(student)
    assert sorted(e["code"] for e in entries) == ["GEAI1001", "GEAI1002"]
    assert entries[0]["bucket"] != entries[1]["bucket"]
    _assert_invariants(student)


def test_delete_empty_group_just_removes_it(client) -> None:
    student = _student_logged_in(client)
    client.post(CREATE_URL, {"name": "空組"}, headers=JSON_ACCEPT)
    gid = _groups(student)[0]["id"]

    response = client.post(DELETE_URL, {"group_id": gid}, headers=JSON_ACCEPT)
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert _groups(student) == []
    assert _entries(student) == []


def test_delete_unknown_group_id_json_404(client) -> None:
    student = _student_logged_in(client)
    response = client.post(
        DELETE_URL, {"group_id": "nope"}, headers=JSON_ACCEPT,
    )
    assert response.status_code == 404
    assert response.json()["ok"] is False


def test_delete_unknown_group_id_form_error_not_500(client) -> None:
    student = _student_logged_in(client)
    response = client.post(DELETE_URL, {"group_id": "nope"})
    assert response.status_code == 302
    assert "candidate_error=" in response["Location"]


# ---------------------------------------------------------------------------
# move
# ---------------------------------------------------------------------------


def test_move_course_to_existing_group(client) -> None:
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI1002", "音樂導論", [{"day": 4, "period": 8}])
    student = _student_logged_in(client)
    _seed_record(
        student,
        entries=[
            {"bucket": "grpA", "code": "GEAI1001"},
            {"bucket": "grpB", "code": "GEAI1002"},
        ],
        groups=[
            {"id": "grpA", "name": "A", "order": 0},
            {"id": "grpB", "name": "B", "order": 1},
        ],
    )

    response = client.post(
        MOVE_URL, {"code": "GEAI1002", "target_group_id": "grpA"},
    )
    assert response.status_code == 302
    assert "candidate_moved" in response["Location"]

    entries = {e["code"]: e["bucket"] for e in _entries(student)}
    assert entries["GEAI1002"] == "grpA"
    assert entries["GEAI1001"] == "grpA"
    # grpB became empty and was reclaimed.
    assert "grpB" not in {g["id"] for g in _groups(student)}
    _assert_invariants(student)


def test_move_keeps_nonempty_source_group(client) -> None:
    teacher = _teacher()
    _course(teacher, "C1", "一", [{"day": 1, "period": 1}])
    _course(teacher, "C2", "二", [{"day": 2, "period": 2}])
    _course(teacher, "C3", "三", [{"day": 3, "period": 3}])
    student = _student_logged_in(client)
    _seed_record(
        student,
        entries=[
            {"bucket": "src", "code": "C1"},
            {"bucket": "src", "code": "C2"},
            {"bucket": "dst", "code": "C3"},
        ],
        groups=[
            {"id": "src", "name": "來源", "order": 0},
            {"id": "dst", "name": "目標", "order": 1},
        ],
    )
    client.post(MOVE_URL, {"code": "C1", "target_group_id": "dst"})
    # src still holds C2, so it survives.
    assert "src" in {g["id"] for g in _groups(student)}
    assert {e["code"]: e["bucket"] for e in _entries(student)}["C1"] == "dst"
    _assert_invariants(student)


def test_move_to_full_group_rejected_json_409(client) -> None:
    teacher = _teacher()
    for i in range(MAX_CANDIDATES_PER_SLOT):
        _course(teacher, f"F{i}", f"滿{i}", [{"day": 1, "period": i + 1}])
    _course(teacher, "EXTRA", "額外", [{"day": 2, "period": 1}])
    student = _student_logged_in(client)
    _seed_record(
        student,
        entries=(
            [{"bucket": "full", "code": f"F{i}"}
             for i in range(MAX_CANDIDATES_PER_SLOT)]
            + [{"bucket": "src", "code": "EXTRA"}]
        ),
        groups=[
            {"id": "full", "name": "已滿", "order": 0},
            {"id": "src", "name": "來源", "order": 1},
        ],
    )

    response = client.post(
        MOVE_URL, {"code": "EXTRA", "target_group_id": "full"},
        headers=JSON_ACCEPT,
    )
    assert response.status_code == 409
    body = response.json()
    assert body["ok"] is False
    assert str(MAX_CANDIDATES_PER_SLOT) in body["error"]
    # Rejected: EXTRA stayed in its source group, nothing silently dropped.
    assert {e["code"]: e["bucket"] for e in _entries(student)}["EXTRA"] == "src"
    _assert_invariants(student)


def test_move_to_full_group_rejected_form_banner(client) -> None:
    teacher = _teacher()
    for i in range(MAX_CANDIDATES_PER_SLOT):
        _course(teacher, f"F{i}", f"滿{i}", [{"day": 1, "period": i + 1}])
    _course(teacher, "EXTRA", "額外", [{"day": 2, "period": 1}])
    student = _student_logged_in(client)
    _seed_record(
        student,
        entries=(
            [{"bucket": "full", "code": f"F{i}"}
             for i in range(MAX_CANDIDATES_PER_SLOT)]
            + [{"bucket": "src", "code": "EXTRA"}]
        ),
        groups=[
            {"id": "full", "name": "已滿", "order": 0},
            {"id": "src", "name": "來源", "order": 1},
        ],
    )
    response = client.post(
        MOVE_URL, {"code": "EXTRA", "target_group_id": "full"},
    )
    assert response.status_code == 302
    assert "candidate_error=" in response["Location"]
    assert {e["code"]: e["bucket"] for e in _entries(student)}["EXTRA"] == "src"


def test_move_unknown_code_json_404(client) -> None:
    student = _student_logged_in(client)
    client.post(CREATE_URL, {"name": "組"}, headers=JSON_ACCEPT)
    gid = _groups(student)[0]["id"]
    response = client.post(
        MOVE_URL, {"code": "NOSUCH", "target_group_id": gid},
        headers=JSON_ACCEPT,
    )
    assert response.status_code == 404
    assert response.json()["ok"] is False


def test_move_unknown_target_group_json_404(client) -> None:
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    response = client.post(
        MOVE_URL, {"code": "GEAI1001", "target_group_id": "ghost"},
        headers=JSON_ACCEPT,
    )
    assert response.status_code == 404
    assert response.json()["ok"] is False
    # The course stayed where it was.
    _assert_invariants(student)


def test_move_to_same_group_is_idempotent_success(client) -> None:
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    gid = _groups(student)[0]["id"]
    response = client.post(
        MOVE_URL, {"code": "GEAI1001", "target_group_id": gid},
        headers=JSON_ACCEPT,
    )
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert {e["code"]: e["bucket"] for e in _entries(student)} == {
        "GEAI1001": gid,
    }
    _assert_invariants(student)


def test_move_keeps_unrelated_empty_group(client) -> None:
    """Moving a course reclaims only its drained source group; an unrelated
    user-created empty group is untouched (as is the target). Guards that
    the source-only reclaim never sweeps up standalone empty groups."""
    teacher = _teacher()
    _course(teacher, "C1", "一", [{"day": 1, "period": 1}])
    _course(teacher, "C2", "二", [{"day": 2, "period": 2}])
    student = _student_logged_in(client)
    _seed_record(
        student,
        entries=[
            {"bucket": "src", "code": "C1"},
            {"bucket": "dst", "code": "C2"},
        ],
        groups=[
            {"id": "src", "name": "來源", "order": 0},
            {"id": "dst", "name": "目標", "order": 1},
            {"id": "keep", "name": "保留空組", "order": 2},
        ],
    )
    client.post(MOVE_URL, {"code": "C1", "target_group_id": "dst"})
    remaining = {g["id"] for g in _groups(student)}
    # src drained by the move → reclaimed; dst and the empty 'keep' survive.
    assert remaining == {"dst", "keep"}
    assert {e["code"]: e["bucket"] for e in _entries(student)} == {
        "C1": "dst", "C2": "dst",
    }
    _assert_invariants(student)


# ---------------------------------------------------------------------------
# empty-group reclaim consistency (remove only drains the source group)
# ---------------------------------------------------------------------------


def test_created_empty_group_survives_remove_of_unrelated_course(client) -> None:
    """A user-created empty group must NOT be reclaimed when an unrelated
    course is removed. Only the source group drained to empty by THIS
    removal is reclaimed, so 「新增組」 isn't silently wiped on the next
    remove."""
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    added_gid = _groups(student)[0]["id"]
    # User creates a fresh empty group to organize candidates into later.
    client.post(CREATE_URL, {"name": "備選"}, headers=JSON_ACCEPT)
    empty_gid = next(g["id"] for g in _groups(student) if g["name"] == "備選")

    response = client.post(REMOVE_URL, {"course_code": "GEAI1001"})
    assert response.status_code == 302

    remaining = {g["id"] for g in _groups(student)}
    assert added_gid not in remaining      # drained → reclaimed
    assert empty_gid in remaining          # user-created empty → kept
    assert _entries(student) == []
    _assert_invariants(student)


# ---------------------------------------------------------------------------
# D — multi-course group keeps its center invariant when one course is removed
# ---------------------------------------------------------------------------


def test_remove_one_of_two_keeps_shared_group_alive(client) -> None:
    """Move C2 into C1's group G (now C1+C2), then remove C1: G must survive
    holding C2, and every entry.bucket must still point at a live group.
    This is the protection case for the ``live_buckets`` retain clause on the
    remove path — a two-course group draining one course keeps the group."""
    teacher = _teacher()
    _course(teacher, "C1", "一", [{"day": 1, "period": 1}])
    _course(teacher, "C2", "二", [{"day": 2, "period": 2}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "C1"})
    client.post(ADD_URL, {"course_code": "C2"})
    entries = _entries(student)
    g_for_c1 = next(e["bucket"] for e in entries if e["code"] == "C1")

    # Merge C2 into C1's group G.
    move_resp = client.post(
        MOVE_URL, {"code": "C2", "target_group_id": g_for_c1},
    )
    assert move_resp.status_code == 302
    both = {e["code"]: e["bucket"] for e in _entries(student)}
    assert both == {"C1": g_for_c1, "C2": g_for_c1}

    # Remove C1 from the shared group.
    response = client.post(REMOVE_URL, {"course_code": "C1", "bucket": g_for_c1})
    assert response.status_code == 302

    # G survives, still holding C2; C1 is gone.
    survivors = {e["code"]: e["bucket"] for e in _entries(student)}
    assert survivors == {"C2": g_for_c1}
    assert g_for_c1 in {g["id"] for g in _groups(student)}
    _assert_invariants(student)


# ---------------------------------------------------------------------------
# E — move / delete missing-field 400 branches
# ---------------------------------------------------------------------------


def test_move_missing_code_rejected_400(client) -> None:
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    gid = _groups(student)[0]["id"]
    response = client.post(
        MOVE_URL, {"target_group_id": gid}, headers=JSON_ACCEPT,
    )
    assert response.status_code == 400
    assert response.json()["ok"] is False


def test_move_missing_target_group_id_rejected_400(client) -> None:
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    response = client.post(
        MOVE_URL, {"code": "GEAI1001"}, headers=JSON_ACCEPT,
    )
    assert response.status_code == 400
    assert response.json()["ok"] is False


def test_delete_missing_group_id_rejected_400(client) -> None:
    student = _student_logged_in(client)
    response = client.post(DELETE_URL, {}, headers=JSON_ACCEPT)
    assert response.status_code == 400
    assert response.json()["ok"] is False


def test_remove_reclaims_only_the_drained_source_group(client) -> None:
    """Two singleton groups plus a standalone empty group: removing one
    course reclaims only its now-empty source; the other course's group and
    the standalone empty group are untouched."""
    teacher = _teacher()
    _course(teacher, "C1", "一", [{"day": 1, "period": 1}])
    _course(teacher, "C2", "二", [{"day": 2, "period": 2}])
    student = _student_logged_in(client)
    _seed_record(
        student,
        entries=[
            {"bucket": "gA", "code": "C1"},
            {"bucket": "gB", "code": "C2"},
        ],
        groups=[
            {"id": "gA", "name": "A", "order": 0},
            {"id": "gB", "name": "B", "order": 1},
            {"id": "gEmpty", "name": "空", "order": 2},  # standalone empty
        ],
    )
    client.post(REMOVE_URL, {"course_code": "C1", "bucket": "gA"})
    remaining = {g["id"] for g in _groups(student)}
    assert remaining == {"gB", "gEmpty"}   # gA drained → gone; others kept
    assert {e["code"]: e["bucket"] for e in _entries(student)} == {"C2": "gB"}
    _assert_invariants(student)


# ---------------------------------------------------------------------------
# anonymous / IDOR guard (all four endpoints)
# ---------------------------------------------------------------------------
# NOTE: must not create any StudentRecord — ``resolve_authenticated_student``
# falls back to the first seeded student under pytest, defeating the branch.


def test_group_endpoints_anonymous_json_403(client) -> None:
    for url in (CREATE_URL, RENAME_URL, DELETE_URL, MOVE_URL):
        response = client.post(url, {}, headers=JSON_ACCEPT)
        assert response.status_code == 403, url
        assert response.json() == {"ok": False, "reason": "anonymous"}
    assert CandidatePoolRecord.objects.count() == 0


def test_group_endpoints_anonymous_form_redirects_to_login(client) -> None:
    for url in (CREATE_URL, RENAME_URL, DELETE_URL, MOVE_URL):
        response = client.post(url, {})
        assert response.status_code == 302, url
        assert "/login/" in response["Location"]
    assert CandidatePoolRecord.objects.count() == 0
