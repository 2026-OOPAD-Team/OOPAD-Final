"""Candidate pool size caps — combination-explosion + unbounded-growth guards.

Problem A (usability regression): every added course became its own group,
so ``generate_combinations`` ran ``itertools.product`` over one axis per
course — 2^N versions. An 18-course conflict-free pool produced 260K
versions in ~2.8 s, past the NFR-3 2 s SLA. The fix caps the pool at
``MAX_POOL_COURSES`` (12) distinct codes so the product stays <= 2^12.

Problem C (unbounded growth): group create had no cap and rename had no
name-length bound. ``MAX_GROUPS`` (30) caps the total group count and
``normalize_groups`` truncates a stored name to ``MAX_GROUP_NAME_LEN`` (50).
"""
from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.planner.candidate_groups import (
    MAX_GROUP_NAME_LEN,
    MAX_GROUPS,
    MAX_POOL_COURSES,
)
from apps.planner.models import CandidatePoolRecord

pytestmark = pytest.mark.django_db

ADD_URL = "/planner/candidates/add/"
CREATE_URL = "/planner/candidates/group/create/"
RENAME_URL = "/planner/candidates/group/rename/"
JSON_ACCEPT = {"Accept": "application/json"}


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授", email="lim@example.edu", department="CSIE", title="教授",
    )


def _course(teacher, code, name, timeslots) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=name, credits=3, teacher=teacher,
        category="elective", timeslots=timeslots, capacity=40,
    )


def _student_logged_in(client: Client) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="lm001", name="上限學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def _make_n_courses(teacher, n: int) -> list[str]:
    """n distinct, mutually non-conflicting courses; return their codes."""
    codes = []
    for i in range(n):
        code = f"LMC{i:03d}"
        # Spread one slot each across days/periods so none conflict.
        day = (i % 5) + 1
        period = (i // 5) + 1
        _course(teacher, code, f"課{i}", [{"day": day, "period": period}])
        codes.append(code)
    return codes


def _pool_entries(student: StudentRecord) -> list[dict]:
    record = CandidatePoolRecord.objects.filter(student=student).first()
    return list(record.entries) if record else []


def _pool_groups(student: StudentRecord) -> list[dict]:
    record = CandidatePoolRecord.objects.filter(student=student).first()
    return list(record.groups) if record else []


def _distinct_codes(student: StudentRecord) -> set[str]:
    return {e["code"] for e in _pool_entries(student)}


# ---------------------------------------------------------------------------
# A — add endpoint pool-size cap
# ---------------------------------------------------------------------------


def test_twelfth_distinct_code_still_adds(client) -> None:
    teacher = _teacher()
    codes = _make_n_courses(teacher, MAX_POOL_COURSES)
    student = _student_logged_in(client)
    for code in codes:
        response = client.post(ADD_URL, {"course_code": code})
        assert response.status_code == 302, code
    # All 12 landed.
    assert _distinct_codes(student) == set(codes)
    assert len(_distinct_codes(student)) == MAX_POOL_COURSES


def test_thirteenth_distinct_code_rejected_json_409(client) -> None:
    teacher = _teacher()
    codes = _make_n_courses(teacher, MAX_POOL_COURSES + 1)
    student = _student_logged_in(client)
    for code in codes[:MAX_POOL_COURSES]:
        client.post(ADD_URL, {"course_code": code})

    response = client.post(
        ADD_URL, {"course_code": codes[MAX_POOL_COURSES]}, headers=JSON_ACCEPT,
    )
    assert response.status_code == 409
    body = response.json()
    assert body["ok"] is False
    assert str(MAX_POOL_COURSES) in body["error"]
    # The 13th course was NOT added.
    assert codes[MAX_POOL_COURSES] not in _distinct_codes(student)
    assert len(_distinct_codes(student)) == MAX_POOL_COURSES


def test_thirteenth_distinct_code_rejected_form_banner(client) -> None:
    teacher = _teacher()
    codes = _make_n_courses(teacher, MAX_POOL_COURSES + 1)
    student = _student_logged_in(client)
    for code in codes[:MAX_POOL_COURSES]:
        client.post(ADD_URL, {"course_code": code})

    response = client.post(ADD_URL, {"course_code": codes[MAX_POOL_COURSES]})
    assert response.status_code == 302
    assert "candidate_error=" in response["Location"]
    assert len(_distinct_codes(student)) == MAX_POOL_COURSES


def test_already_pooled_code_idempotent_even_at_cap(client) -> None:
    """A code already in the pool re-adds idempotently even when the pool is
    full — the cap only blocks NEW distinct codes."""
    teacher = _teacher()
    codes = _make_n_courses(teacher, MAX_POOL_COURSES)
    student = _student_logged_in(client)
    for code in codes:
        client.post(ADD_URL, {"course_code": code})

    response = client.post(ADD_URL, {"course_code": codes[0]}, headers=JSON_ACCEPT)
    assert response.status_code == 200
    assert response.json()["ok"] is True
    # No growth, no duplicate.
    assert len(_pool_entries(student)) == MAX_POOL_COURSES
    assert len(_distinct_codes(student)) == MAX_POOL_COURSES


# ---------------------------------------------------------------------------
# A — deep-link (?slot=) merge respects the same cap and flags the payload
# ---------------------------------------------------------------------------


def test_deep_link_capped_at_pool_max_and_flags_full(client) -> None:
    teacher = _teacher()
    codes = _make_n_courses(teacher, MAX_POOL_COURSES + 3)
    student = _student_logged_in(client)

    query = "?" + "&".join(f"slot=建議{i}:{code}" for i, code in enumerate(codes))
    response = client.get(f"/planner/{query}")
    assert response.status_code == 200
    payload = json.loads(response.context["planner_payload"])

    # Only 12 distinct codes were folded in; the rest were dropped.
    assert len(_distinct_codes(student)) == MAX_POOL_COURSES
    # The payload flags that the pool hit its cap so the UI can warn.
    assert payload["candidate_pool_full"] is True


def test_deep_link_within_cap_does_not_flag_full(client) -> None:
    teacher = _teacher()
    codes = _make_n_courses(teacher, 3)
    student = _student_logged_in(client)

    query = "?" + "&".join(f"slot=建議{i}:{code}" for i, code in enumerate(codes))
    response = client.get(f"/planner/{query}")
    payload = json.loads(response.context["planner_payload"])
    assert len(_distinct_codes(student)) == 3
    assert payload["candidate_pool_full"] is False


# ---------------------------------------------------------------------------
# C — group-count cap and name-length cap
# ---------------------------------------------------------------------------


def test_group_create_beyond_max_groups_rejected(client) -> None:
    student = _student_logged_in(client)
    # Seed exactly MAX_GROUPS empty groups so the next create is over the cap.
    groups = [
        {"id": f"g{i:03d}", "name": f"組{i}", "order": i}
        for i in range(MAX_GROUPS)
    ]
    CandidatePoolRecord.objects.update_or_create(
        student=student, defaults={"entries": [], "groups": groups},
    )

    response = client.post(CREATE_URL, {"name": "超額組"}, headers=JSON_ACCEPT)
    assert response.status_code == 409
    body = response.json()
    assert body["ok"] is False
    assert str(MAX_GROUPS) in body["error"]
    # No 31st group was written.
    assert len(_pool_groups(student)) == MAX_GROUPS


def test_group_create_at_max_minus_one_still_allowed(client) -> None:
    student = _student_logged_in(client)
    groups = [
        {"id": f"g{i:03d}", "name": f"組{i}", "order": i}
        for i in range(MAX_GROUPS - 1)
    ]
    CandidatePoolRecord.objects.update_or_create(
        student=student, defaults={"entries": [], "groups": groups},
    )
    response = client.post(CREATE_URL, {"name": "最後一組"}, headers=JSON_ACCEPT)
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert len(_pool_groups(student)) == MAX_GROUPS


def test_rename_overlong_name_is_truncated(client) -> None:
    student = _student_logged_in(client)
    client.post(CREATE_URL, {"name": "原名"}, headers=JSON_ACCEPT)
    gid = _pool_groups(student)[0]["id"]

    overlong = "字" * (MAX_GROUP_NAME_LEN + 20)
    response = client.post(
        RENAME_URL, {"group_id": gid, "name": overlong}, headers=JSON_ACCEPT,
    )
    assert response.status_code == 200
    stored = _pool_groups(student)[0]["name"]
    assert len(stored) == MAX_GROUP_NAME_LEN
    assert stored == overlong[:MAX_GROUP_NAME_LEN]
