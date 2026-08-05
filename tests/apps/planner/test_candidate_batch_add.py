"""CandidateBatchAddView — POST /planner/candidates/batch-add/.

Shared batch-add endpoint that F23 (batch page multi-select) and F26
(future-plan-to-pool flow) will both call. Mirrors CandidateAddView's
per-course semantics (one fresh group per newly added distinct code,
idempotent re-add, MAX_POOL_COURSES total cap) but processes a whole list
of course codes in one request and reports every code into exactly one
outcome bucket: added / skipped_exists / skipped_enrolled / skipped_full /
unknown. The skipped_enrolled half of the pool/enrolled disjointness
invariant is pinned in ``test_pool_enrolled_disjoint``.
"""
from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.planner.candidate_groups import MAX_POOL_COURSES
from apps.planner.models import CandidatePoolRecord

pytestmark = pytest.mark.django_db

ADD_URL = "/planner/candidates/add/"
BATCH_ADD_URL = "/planner/candidates/batch-add/"
JSON_ACCEPT = {"Accept": "application/json"}


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授", email="batch-cand@example.edu", department="CSIE", title="教授",
    )


def _course(teacher, code, name, timeslots) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=name, credits=3, teacher=teacher,
        category="elective", timeslots=timeslots, capacity=40,
    )


def _make_n_courses(teacher, n: int, prefix: str = "BAT") -> list[str]:
    """n distinct, mutually non-conflicting courses; return their codes.

    ``prefix`` must be unique per call within a test — several tests here
    build more than one course batch, and a repeated ``BAT000``-style code
    across calls collides on the ``(school, code)`` unique constraint.
    """
    codes = []
    for i in range(n):
        code = f"{prefix}{i:03d}"
        day = (i % 5) + 1
        period = (i // 5) + 1
        _course(teacher, code, f"批次課{prefix}{i}", [{"day": day, "period": period}])
        codes.append(code)
    return codes


def _student_logged_in(client: Client) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="bc001", name="批次候選學生", department="CSIE", grade=2,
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


def _post_form_batch(client: Client, codes: list[str], **extra):
    return client.post(BATCH_ADD_URL, {"course_code": codes, **extra})


def _post_json_batch(client: Client, codes: list[str]):
    return client.post(
        BATCH_ADD_URL,
        data=json.dumps({"course_codes": codes}),
        content_type="application/json",
    )


# ---------------------------------------------------------------------------
# (a) three new courses -> three fresh groups
# ---------------------------------------------------------------------------


def test_batch_add_three_new_courses_creates_three_groups(client) -> None:
    teacher = _teacher()
    codes = _make_n_courses(teacher, 3)
    student = _student_logged_in(client)

    response = _post_json_batch(client, codes)
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["ok"] is True
    assert body["added"] == codes
    assert body["skipped_exists"] == []
    assert body["skipped_full"] == []
    assert body["unknown"] == []

    groups = _pool_groups(student)
    assert len(groups) == 3
    assert [g["order"] for g in groups] == [0, 1, 2]
    assert len({g["id"] for g in groups}) == 3
    entries = _pool_entries(student)
    assert [e["code"] for e in entries] == codes
    # Every course landed in its OWN group — one course per group.
    group_ids_by_code = {e["code"]: e["bucket"] for e in entries}
    assert len(set(group_ids_by_code.values())) == 3


def test_batch_add_form_multi_value_creates_three_groups(client) -> None:
    """The form path must accept repeated ``course_code`` values."""
    teacher = _teacher()
    codes = _make_n_courses(teacher, 3)
    student = _student_logged_in(client)

    response = _post_form_batch(client, codes)
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("planner:planner"))
    assert "candidate_batch_added=3" in response["Location"]
    assert len(_pool_groups(student)) == 3
    assert [e["code"] for e in _pool_entries(student)] == codes


# ---------------------------------------------------------------------------
# (b) already-pooled code is reported skipped_exists, not duplicated
# ---------------------------------------------------------------------------


def test_batch_add_skips_code_already_in_pool(client) -> None:
    teacher = _teacher()
    codes = _make_n_courses(teacher, 3)
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": codes[0]})
    existing_group_id = _pool_groups(student)[0]["id"]

    response = _post_json_batch(client, codes)
    assert response.status_code == 200
    body = response.json()
    assert body["added"] == codes[1:]
    assert body["skipped_exists"] == [codes[0]]
    assert body["skipped_full"] == []
    assert body["unknown"] == []

    groups = _pool_groups(student)
    # Still exactly 3 groups total: the pre-existing one, plus one each for
    # the two newly added courses. codes[0] did NOT spawn a second group.
    assert len(groups) == 3
    entries = _pool_entries(student)
    assert [e["code"] for e in entries] == codes
    assert next(e["bucket"] for e in entries if e["code"] == codes[0]) == existing_group_id


# ---------------------------------------------------------------------------
# (c) unknown course code is reported, never added, never 500
# ---------------------------------------------------------------------------


def test_batch_add_unknown_code_reported(client) -> None:
    teacher = _teacher()
    codes = _make_n_courses(teacher, 2)
    student = _student_logged_in(client)

    response = _post_json_batch(client, [codes[0], "NOSUCH999", codes[1]])
    assert response.status_code == 200
    body = response.json()
    assert body["added"] == [codes[0], codes[1]]
    assert body["unknown"] == ["NOSUCH999"]
    assert body["skipped_exists"] == []
    assert body["skipped_full"] == []
    assert {e["code"] for e in _pool_entries(student)} == set(codes)
    assert "NOSUCH999" not in {e["code"] for e in _pool_entries(student)}


# ---------------------------------------------------------------------------
# (d) MAX_POOL_COURSES cap — added up to the cap, rest skipped_full
# ---------------------------------------------------------------------------


def test_batch_add_respects_pool_cap_reports_skipped_full(client) -> None:
    teacher = _teacher()
    prefill_n = MAX_POOL_COURSES - 2  # pool already holds 10 of 12
    prefill_codes = _make_n_courses(teacher, prefill_n, prefix="PRE")
    batch_codes = _make_n_courses(teacher, 5, prefix="NEW")
    student = _student_logged_in(client)
    for code in prefill_codes:
        client.post(ADD_URL, {"course_code": code})
    assert len(_pool_entries(student)) == prefill_n

    response = _post_json_batch(client, batch_codes)
    assert response.status_code == 200
    body = response.json()
    assert len(body["added"]) == 2
    assert len(body["skipped_full"]) == 3
    assert body["added"] == batch_codes[:2]
    assert body["skipped_full"] == batch_codes[2:]
    assert body["skipped_exists"] == []
    assert body["unknown"] == []

    entries = _pool_entries(student)
    distinct_codes = {e["code"] for e in entries}
    assert len(distinct_codes) == MAX_POOL_COURSES
    for code in batch_codes[2:]:
        assert code not in distinct_codes


def test_batch_add_form_cap_banner_reports_skipped_count(client) -> None:
    teacher = _teacher()
    prefill_codes = _make_n_courses(teacher, MAX_POOL_COURSES - 1, prefix="PRE")
    batch_codes = _make_n_courses(teacher, 3, prefix="NEW")
    student = _student_logged_in(client)
    for code in prefill_codes:
        client.post(ADD_URL, {"course_code": code})

    response = _post_form_batch(client, batch_codes)
    assert response.status_code == 302
    assert "candidate_batch_added=1" in response["Location"]
    assert "candidate_batch_skipped=2" in response["Location"]
    assert len({e["code"] for e in _pool_entries(student)}) == MAX_POOL_COURSES


# ---------------------------------------------------------------------------
# (e) anonymous access
# ---------------------------------------------------------------------------


def test_batch_add_anonymous_form_redirects_to_login(client) -> None:
    teacher = _teacher()
    codes = _make_n_courses(teacher, 2)
    response = _post_form_batch(client, codes)
    assert response.status_code == 302
    assert "/login/" in response["Location"]
    assert CandidatePoolRecord.objects.count() == 0


def test_batch_add_anonymous_json_403(client) -> None:
    teacher = _teacher()
    codes = _make_n_courses(teacher, 2)
    response = _post_json_batch(client, codes)
    assert response.status_code == 403
    assert response.json() == {"ok": False, "reason": "anonymous"}
    assert CandidatePoolRecord.objects.count() == 0


# ---------------------------------------------------------------------------
# (f) empty course list -> visible error, never 500
# ---------------------------------------------------------------------------


def test_batch_add_empty_list_json_400_not_500(client) -> None:
    _student_logged_in(client)
    response = _post_json_batch(client, [])
    assert response.status_code == 400
    body = response.json()
    assert body["ok"] is False
    assert body["error"]


def test_batch_add_empty_form_list_redirects_with_error_banner(client) -> None:
    _student_logged_in(client)
    response = client.post(BATCH_ADD_URL, {})
    assert response.status_code == 302
    assert "candidate_error=" in response["Location"]
    assert CandidatePoolRecord.objects.count() == 0 or _pool_entries(
        StudentRecord.objects.get(student_id="bc001"),
    ) == []


def test_batch_add_blank_only_codes_treated_as_empty(client) -> None:
    """Whitespace-only entries must not count as "something selected"."""
    _student_logged_in(client)
    response = client.post(BATCH_ADD_URL, {"course_code": ["", "   "]})
    assert response.status_code == 302
    assert "candidate_error=" in response["Location"]


# ---------------------------------------------------------------------------
# (g) invariant — every persisted entry.bucket points at an existing group
# ---------------------------------------------------------------------------


def test_batch_add_invariant_every_entry_bucket_points_to_existing_group(client) -> None:
    teacher = _teacher()
    prefill_codes = _make_n_courses(teacher, MAX_POOL_COURSES - 1)
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": prefill_codes[0]})
    remaining_prefill = prefill_codes[1:]

    batch_codes = remaining_prefill + ["UNKNOWNXX"]
    response = _post_json_batch(client, batch_codes)
    assert response.status_code == 200

    entries = _pool_entries(student)
    group_ids = {g["id"] for g in _pool_groups(student)}
    assert entries  # sanity: something was persisted
    for entry in entries:
        assert entry["bucket"] in group_ids


# ---------------------------------------------------------------------------
# (h) JSON success shape carries groups + buckets alongside the classification
# ---------------------------------------------------------------------------


def test_batch_add_json_shape_carries_groups_and_buckets(client) -> None:
    teacher = _teacher()
    codes = _make_n_courses(teacher, 2)
    student = _student_logged_in(client)

    response = _post_json_batch(client, codes)
    assert response.status_code == 200
    body = response.json()
    assert set(body.keys()) >= {
        "ok", "groups", "buckets", "added", "skipped_exists",
        "skipped_enrolled", "skipped_full", "unknown",
    }
    groups = _pool_groups(student)
    assert body["groups"] == groups
    assert {b["id"] for b in body["buckets"]} == {g["id"] for g in groups}
