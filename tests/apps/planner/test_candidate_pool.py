"""Persisted candidate pool — CandidateAddView / CandidateRemoveView.

The UC-3 candidate pool used to exist only as ``?slot=<bucket>:<code>``
query params parsed by PlannerView, so navigating to a plain /planner/
URL dropped the whole pool. These tests pin the durable replacement:
POST endpoints writing CandidatePoolRecord plus the PlannerView merge
that loads persisted entries on every render.
"""
from __future__ import annotations

import json
from urllib.parse import parse_qsl, urlsplit

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.planner.models import CandidatePoolRecord

pytestmark = pytest.mark.django_db

ADD_URL = "/planner/candidates/add/"
REMOVE_URL = "/planner/candidates/remove/"
JSON_ACCEPT = {"Accept": "application/json"}


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授", email="pool@example.edu", department="CSIE", title="教授",
    )


def _course(teacher, code, name, timeslots) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=name, credits=3, teacher=teacher,
        category="elective", timeslots=timeslots, capacity=40,
    )


def _student_logged_in(client: Client) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="cp001", name="候補學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def _pool_entries(student: StudentRecord) -> list[dict]:
    record = CandidatePoolRecord.objects.filter(student=student).first()
    return list(record.entries) if record else []


def _pool_groups(student: StudentRecord) -> list[dict]:
    record = CandidatePoolRecord.objects.filter(student=student).first()
    return list(record.groups) if record else []


def _planner_buckets(client: Client, query: str = "") -> list[dict]:
    response = client.get(f"/planner/{query}")
    assert response.status_code == 200
    payload = json.loads(response.context["planner_payload"])
    return payload["candidate_buckets"]


# ---------------------------------------------------------------------------
# (a) add persists across plain GETs
# ---------------------------------------------------------------------------


def test_add_persists_and_plain_planner_get_shows_candidate(client) -> None:
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)

    response = client.post(ADD_URL, {"course_code": "GEAI1001"})
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("planner:planner"))
    assert "candidate_added=GEAI1001" in response["Location"]
    # The added course becomes its own group; its entry.bucket is that
    # group's generated id, not a shared "g1".
    groups = _pool_groups(student)
    assert [g["name"] for g in groups] == [""]
    assert _pool_entries(student) == [
        {"bucket": groups[0]["id"], "code": "GEAI1001"},
    ]

    # The whole point: NO ?slot= params, the pool still renders.
    buckets = _planner_buckets(client)
    codes = [c for b in buckets for c in b["candidates"]]
    assert "GEAI1001" in codes


def test_add_creates_one_group_per_course(client) -> None:
    """Adding a course creates one candidate group with a fresh, opaque id
    (no shared ``g1`` bucket any more), a blank name, and order 0 for the
    first group."""
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})

    groups = _pool_groups(student)
    assert len(groups) == 1
    assert groups[0]["name"] == ""
    assert groups[0]["order"] == 0
    assert groups[0]["id"] not in ("", "g1")
    assert _pool_entries(student) == [
        {"bucket": groups[0]["id"], "code": "GEAI1001"},
    ]


def test_add_two_different_courses_creates_two_ordered_groups(client) -> None:
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI1002", "音樂導論", [{"day": 4, "period": 8}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    client.post(ADD_URL, {"course_code": "GEAI1002"})

    groups = _pool_groups(student)
    assert len(groups) == 2
    assert [g["order"] for g in groups] == [0, 1]
    assert len({g["id"] for g in groups}) == 2
    entries = _pool_entries(student)
    assert [e["code"] for e in entries] == ["GEAI1001", "GEAI1002"]
    # Each course sits in its own distinct group.
    assert entries[0]["bucket"] == groups[0]["id"]
    assert entries[1]["bucket"] == groups[1]["id"]


def test_add_json_returns_buckets_payload(client) -> None:
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    response = client.post(
        ADD_URL, {"course_code": "GEAI1001"}, headers=JSON_ACCEPT,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    group_id = _pool_groups(student)[0]["id"]
    # Same shape as planner_payload.candidate_buckets; a blank-named group
    # falls back to its single course code for the label.
    assert body["buckets"] == [{
        "id": group_id, "label": "GEAI1001",
        "candidates": ["GEAI1001"], "picked": None,
    }]


# ---------------------------------------------------------------------------
# (b) duplicate add is idempotent
# ---------------------------------------------------------------------------


def test_duplicate_add_is_idempotent(client) -> None:
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    for _ in range(2):
        response = client.post(ADD_URL, {"course_code": "GEAI1001"})
        assert response.status_code == 302
    # Re-adding the same code neither duplicates the entry nor spawns a
    # second group.
    assert len(_pool_entries(student)) == 1
    assert len(_pool_groups(student)) == 1
    assert _pool_entries(student)[0]["code"] == "GEAI1001"


def test_same_code_added_twice_stays_one_group(client) -> None:
    """A course already anywhere in the pool is idempotent on re-add: the
    posted ``bucket`` is ignored and no second group is created."""
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001", "bucket": "wed5"})
    client.post(ADD_URL, {"course_code": "GEAI1001", "bucket": "thu8"})
    assert len(_pool_groups(student)) == 1
    entries = _pool_entries(student)
    assert len(entries) == 1
    assert entries[0]["code"] == "GEAI1001"


# ---------------------------------------------------------------------------
# (c) remove deletes the entry
# ---------------------------------------------------------------------------


def test_remove_reclaims_the_emptied_group(client) -> None:
    """Removing a course drops its entry AND reclaims the now-empty group,
    leaving the other course's group untouched."""
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI1002", "音樂導論", [{"day": 4, "period": 8}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    client.post(ADD_URL, {"course_code": "GEAI1002"})
    entries = _pool_entries(student)
    group_for_1 = next(e["bucket"] for e in entries if e["code"] == "GEAI1001")

    response = client.post(
        REMOVE_URL, {"course_code": "GEAI1001", "bucket": group_for_1},
    )
    assert response.status_code == 302
    assert "candidate_removed=GEAI1001" in response["Location"]
    # The emptied group is reclaimed; only GEAI1002's group survives.
    remaining = _pool_groups(student)
    assert group_for_1 not in {g["id"] for g in remaining}
    assert len(remaining) == 1
    assert [e["code"] for e in _pool_entries(student)] == ["GEAI1002"]


def test_remove_without_bucket_drops_code_from_every_group(client) -> None:
    """Omitting ``bucket`` removes the code from every group it sits in and
    reclaims each group left empty. Uses a hand-built two-group record to
    exercise the multi-group removal path directly."""
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    CandidatePoolRecord.objects.update_or_create(
        student=student,
        defaults={
            "entries": [
                {"bucket": "grpA", "code": "GEAI1001"},
                {"bucket": "grpB", "code": "GEAI1001"},
            ],
            "groups": [
                {"id": "grpA", "name": "早組", "order": 0},
                {"id": "grpB", "name": "晚組", "order": 1},
            ],
        },
    )

    response = client.post(
        REMOVE_URL, {"course_code": "GEAI1001"}, headers=JSON_ACCEPT,
    )
    assert response.status_code == 200
    # Problem B: remove now returns the full groups list too (both source
    # groups here drained to empty and were reclaimed, so groups == []).
    assert response.json() == {"ok": True, "groups": [], "buckets": []}
    assert _pool_entries(student) == []
    # Both now-empty groups are reclaimed.
    assert _pool_groups(student) == []

    # And the planner page no longer shows the candidate.
    assert _planner_buckets(client) == []


def test_remove_absent_code_is_noop_success(client) -> None:
    student = _student_logged_in(client)
    response = client.post(REMOVE_URL, {"course_code": "NOSUCH"})
    assert response.status_code == 302
    assert "candidate_removed=NOSUCH" in response["Location"]
    assert _pool_entries(student) == []


def test_remove_response_carries_full_groups_incl_empty(client) -> None:
    """Problem B: the remove success JSON must carry the full ``groups`` list
    (like the group-CRUD endpoints), so a user-created empty group survives
    in the client's rebuilt pool instead of vanishing until reload. The
    server intentionally keeps such an empty group (it is not the drained
    source), but ``buckets`` omits codeless groups — only ``groups`` proves
    it survived."""
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    # A user-created empty group to organize candidates into later.
    client.post(
        "/planner/candidates/group/create/", {"name": "備選"},
        headers=JSON_ACCEPT,
    )
    empty_gid = next(g["id"] for g in _pool_groups(student) if g["name"] == "備選")

    response = client.post(
        REMOVE_URL, {"course_code": "GEAI1001"}, headers=JSON_ACCEPT,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    # New shape: groups present alongside buckets.
    assert "groups" in body
    # The removed course's own group drained → reclaimed and absent from
    # buckets. The user-created empty group survives in ``groups`` even
    # though it contributes no bucket.
    assert body["buckets"] == []
    assert empty_gid in {g["id"] for g in body["groups"]}
    # And it survives in storage too.
    assert empty_gid in {g["id"] for g in _pool_groups(student)}


# ---------------------------------------------------------------------------
# (d) ?slot= deep link persists into the pool
# ---------------------------------------------------------------------------


def test_slot_deep_link_persists_into_pool(client) -> None:
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)

    buckets = _planner_buckets(client, "?slot=wed5:GEAI1001")
    # The deep link now folds in as a real named group: a fresh opaque id,
    # the deep-link label as its name, and the course as its only member —
    # a manageable isGroup, not a groupless orphan bucket.
    groups = _pool_groups(student)
    assert len(groups) == 1
    gid = groups[0]["id"]
    assert groups[0]["name"] == "wed5"
    assert gid != "wed5"  # opaque id, never the (possibly long) label
    assert [b["id"] for b in buckets] == [gid]
    assert buckets[0]["label"] == "wed5"
    assert buckets[0]["candidates"] == ["GEAI1001"]
    # Intentional GET side effect: the deep-link course is now saved, its
    # entry pointing at the new group id (not the raw label).
    assert _pool_entries(student) == [{"bucket": gid, "code": "GEAI1001"}]

    # A later plain GET keeps showing the candidate, still one group.
    buckets = _planner_buckets(client)
    assert [b["id"] for b in buckets] == [gid]
    assert buckets[0]["candidates"] == ["GEAI1001"]
    assert len(_pool_groups(student)) == 1


def test_slot_deep_link_merges_with_persisted_entries(client) -> None:
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI1002", "音樂導論", [{"day": 4, "period": 8}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    group_id = _pool_groups(student)[0]["id"]

    buckets = _planner_buckets(client, "?slot=thu8:GEAI1002")
    # The persisted group renders by its group id; the deep-link course now
    # becomes its OWN named group (name "thu8") appended after — no longer
    # a groupless orphan bucket.
    groups = {g["id"]: g["name"] for g in _pool_groups(student)}
    assert group_id in groups
    deep_gid = next(gid for gid, name in groups.items() if name == "thu8")
    assert deep_gid != "thu8"
    assert {b["id"] for b in buckets} == {group_id, deep_gid}
    assert _pool_entries(student) == [
        {"bucket": group_id, "code": "GEAI1001"},
        {"bucket": deep_gid, "code": "GEAI1002"},
    ]


def test_slot_deep_link_group_survives_repeat_get_idempotently(client) -> None:
    """Every GET re-parses ?slot=, so the deep-link merge must be idempotent
    by code: visiting the same deep link twice must not grow the pool or
    spawn a duplicate group."""
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)

    _planner_buckets(client, "?slot=建議1:GEAI1001")
    first_groups = _pool_groups(student)
    first_entries = _pool_entries(student)
    assert len(first_groups) == 1
    assert first_groups[0]["name"] == "建議1"

    # Second identical GET must be a structural no-op.
    _planner_buckets(client, "?slot=建議1:GEAI1001")
    assert _pool_groups(student) == first_groups
    assert _pool_entries(student) == first_entries


def test_slot_deep_link_skips_code_already_in_pool(client) -> None:
    """A deep link for a course already in the pool (added via 加入候選 into
    its own group) must not build a second group or re-add the course."""
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    gid = _pool_groups(student)[0]["id"]

    _planner_buckets(client, "?slot=建議1:GEAI1001")
    # Still exactly the add's group, unchanged; no duplicate entry, no
    # second "建議1" group spawned.
    assert _pool_groups(student) == [{"id": gid, "name": "", "order": 0}]
    assert _pool_entries(student) == [{"bucket": gid, "code": "GEAI1001"}]


def test_planner_buckets_follow_group_order_and_use_names(client) -> None:
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI1002", "音樂導論", [{"day": 4, "period": 8}])
    student = _student_logged_in(client)
    CandidatePoolRecord.objects.update_or_create(
        student=student,
        defaults={
            "entries": [
                {"bucket": "g_art", "code": "GEAI1001"},
                {"bucket": "g_music", "code": "GEAI1002"},
            ],
            "groups": [
                {"id": "g_music", "name": "音樂類", "order": 1},
                {"id": "g_art", "name": "藝術類", "order": 0},
            ],
        },
    )
    buckets = _planner_buckets(client)
    # Rendered in stored group order (order 0 before order 1), labelled by
    # the group name.
    assert [(b["id"], b["label"]) for b in buckets] == [
        ("g_art", "藝術類"),
        ("g_music", "音樂類"),
    ]


def test_orphan_bucket_without_group_still_renders(client) -> None:
    """An entry whose bucket has no matching group (unmigrated ``g1`` data)
    must still render — as a synthetic trailing group keyed by the raw
    bucket — never vanish or 500."""
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI1002", "音樂導論", [{"day": 4, "period": 8}])
    student = _student_logged_in(client)
    CandidatePoolRecord.objects.update_or_create(
        student=student,
        defaults={
            "entries": [
                {"bucket": "named", "code": "GEAI1001"},
                {"bucket": "g1", "code": "GEAI1002"},  # legacy orphan
            ],
            "groups": [
                {"id": "named", "name": "藝術類", "order": 0},
            ],
        },
    )
    buckets = _planner_buckets(client)
    # Named group first, orphan appended after keeping its raw bucket id.
    assert [b["id"] for b in buckets] == ["named", "g1"]
    assert buckets[0]["label"] == "藝術類"
    assert buckets[1]["candidates"] == ["GEAI1002"]
    assert buckets[1]["label"]  # never blank


def test_slot_deep_link_with_unknown_code_is_not_persisted(client) -> None:
    student = _student_logged_in(client)
    buckets = _planner_buckets(client, "?slot=wed5:NOSUCH")
    assert buckets == []
    assert _pool_entries(student) == []


# ---------------------------------------------------------------------------
# (e) anonymous access
# ---------------------------------------------------------------------------
# NOTE: these tests must not create any StudentRecord — under pytest
# ``resolve_authenticated_student`` falls back to the first seeded
# student, which would defeat the anonymous branch.


def test_anonymous_form_post_redirects_to_login(client) -> None:
    from urllib.parse import quote

    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    for url in (ADD_URL, REMOVE_URL):
        # No "next" posted: the login redirect defaults to the planner.
        response = client.post(url, {"course_code": "GEAI1001"})
        assert response.status_code == 302
        assert "/login/" in response["Location"]
        assert f"next={quote(reverse('planner:planner'), safe='')}" in response["Location"]
        # A same-origin "next" is carried through so the user returns to
        # the page they clicked 加入候選 on after logging in.
        origin = "/search/?q=ai&page=2"
        response = client.post(url, {"course_code": "GEAI1001", "next": origin})
        assert response.status_code == 302
        assert "/login/" in response["Location"]
        assert f"next={quote(origin, safe='')}" in response["Location"]
    assert CandidatePoolRecord.objects.count() == 0


def test_anonymous_json_post_403(client) -> None:
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    for url in (ADD_URL, REMOVE_URL):
        response = client.post(
            url, {"course_code": "GEAI1001"}, headers=JSON_ACCEPT,
        )
        assert response.status_code == 403
        assert response.json() == {"ok": False, "reason": "anonymous"}
    assert CandidatePoolRecord.objects.count() == 0


# ---------------------------------------------------------------------------
# (f) unknown course code does not 500
# ---------------------------------------------------------------------------


def test_add_unknown_code_redirects_with_error_param(client) -> None:
    student = _student_logged_in(client)
    response = client.post(ADD_URL, {"course_code": "NOSUCH"})
    assert response.status_code == 302
    assert "candidate_error=" in response["Location"]
    assert _pool_entries(student) == []


def test_add_unknown_code_json_400(client) -> None:
    _student_logged_in(client)
    response = client.post(
        ADD_URL, {"course_code": "NOSUCH"}, headers=JSON_ACCEPT,
    )
    assert response.status_code == 400
    body = response.json()
    assert body["ok"] is False
    assert "NOSUCH" in body["error"]


def test_add_missing_code_is_rejected_not_500(client) -> None:
    _student_logged_in(client)
    response = client.post(ADD_URL, {})
    assert response.status_code == 302
    assert "candidate_error=" in response["Location"]


# ---------------------------------------------------------------------------
# (g) query-bearing next stays well-formed
# ---------------------------------------------------------------------------


def test_next_with_existing_query_keeps_single_question_mark(client) -> None:
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    _student_logged_in(client)
    response = client.post(
        ADD_URL,
        {
            "course_code": "GEAI1001",
            "bucket": "wed5",
            "next": f"{reverse('planner:planner')}?foo=1",
        },
    )
    assert response.status_code == 302
    location = response["Location"]
    assert location.count("?") == 1
    query = dict(parse_qsl(urlsplit(location).query))
    assert query["foo"] == "1"
    assert query["candidate_added"] == "GEAI1001"


# ---------------------------------------------------------------------------
# (h) catalog gaps must not erase persisted entries
# ---------------------------------------------------------------------------


def test_unresolvable_persisted_entry_survives_planner_get(client) -> None:
    """A pool entry whose course vanished from the catalog (e.g. during a
    re-import window) is skipped at render time but kept in storage, and
    reappears once the course exists again."""
    teacher = _teacher()
    course = _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    group_id = _pool_groups(student)[0]["id"]

    course.delete()

    # Render skips the unresolvable entry...
    assert _planner_buckets(client) == []
    # ...but the GET must NOT prune it from storage.
    assert _pool_entries(student) == [{"bucket": group_id, "code": "GEAI1001"}]

    # Re-import finished — the persisted entry renders again.
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    buckets = _planner_buckets(client)
    assert [b["id"] for b in buckets] == [group_id]
    assert buckets[0]["candidates"] == ["GEAI1001"]


def test_offsite_next_falls_back_to_planner(client) -> None:
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    _student_logged_in(client)
    response = client.post(
        ADD_URL,
        {
            "course_code": "GEAI1001",
            "next": "https://evil.example/steal",
        },
    )
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("planner:planner"))
    assert "evil.example" not in response["Location"]
