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

    response = client.post(
        ADD_URL, {"course_code": "GEAI1001", "bucket": "wed5"},
    )
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("planner:planner"))
    assert "candidate_added=GEAI1001" in response["Location"]
    assert _pool_entries(student) == [{"bucket": "wed5", "code": "GEAI1001"}]

    # The whole point: NO ?slot= params, the pool still renders.
    buckets = _planner_buckets(client)
    matching = [b for b in buckets if b["id"] == "wed5"]
    assert matching, "persisted candidate missing from candidate_buckets"
    assert "GEAI1001" in matching[0]["candidates"]


def test_add_defaults_bucket_to_g1(client) -> None:
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001"})
    assert _pool_entries(student) == [{"bucket": "g1", "code": "GEAI1001"}]


def test_add_json_returns_buckets_payload(client) -> None:
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    _student_logged_in(client)
    response = client.post(
        ADD_URL,
        {"course_code": "GEAI1001", "bucket": "wed5"},
        headers=JSON_ACCEPT,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    # Same shape as planner_payload.candidate_buckets.
    assert body["buckets"] == [{
        "id": "wed5", "label": "wed5",
        "candidates": ["GEAI1001"], "picked": None,
    }]


# ---------------------------------------------------------------------------
# (b) duplicate add is idempotent
# ---------------------------------------------------------------------------


def test_duplicate_add_is_idempotent(client) -> None:
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    for _ in range(2):
        response = client.post(
            ADD_URL, {"course_code": "GEAI1001", "bucket": "wed5"},
        )
        assert response.status_code == 302
    assert _pool_entries(student) == [{"bucket": "wed5", "code": "GEAI1001"}]


def test_same_code_in_two_buckets_keeps_both(client) -> None:
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001", "bucket": "wed5"})
    client.post(ADD_URL, {"course_code": "GEAI1001", "bucket": "thu8"})
    assert _pool_entries(student) == [
        {"bucket": "wed5", "code": "GEAI1001"},
        {"bucket": "thu8", "code": "GEAI1001"},
    ]


# ---------------------------------------------------------------------------
# (c) remove deletes the entry
# ---------------------------------------------------------------------------


def test_remove_deletes_entry_from_named_bucket(client) -> None:
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001", "bucket": "wed5"})
    client.post(ADD_URL, {"course_code": "GEAI1001", "bucket": "thu8"})

    response = client.post(
        REMOVE_URL, {"course_code": "GEAI1001", "bucket": "wed5"},
    )
    assert response.status_code == 302
    assert "candidate_removed=GEAI1001" in response["Location"]
    # Only the named bucket loses the code.
    assert _pool_entries(student) == [{"bucket": "thu8", "code": "GEAI1001"}]


def test_remove_without_bucket_drops_code_from_every_bucket(client) -> None:
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001", "bucket": "wed5"})
    client.post(ADD_URL, {"course_code": "GEAI1001", "bucket": "thu8"})

    response = client.post(
        REMOVE_URL,
        {"course_code": "GEAI1001"},
        headers=JSON_ACCEPT,
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True, "buckets": []}
    assert _pool_entries(student) == []

    # And the planner page no longer shows the candidate.
    assert _planner_buckets(client) == []


def test_remove_absent_code_is_noop_success(client) -> None:
    student = _student_logged_in(client)
    response = client.post(REMOVE_URL, {"course_code": "NOSUCH"})
    assert response.status_code == 302
    assert "candidate_removed=NOSUCH" in response["Location"]
    assert _pool_entries(student) == []


# ---------------------------------------------------------------------------
# (d) ?slot= deep link persists into the pool
# ---------------------------------------------------------------------------


def test_slot_deep_link_persists_into_pool(client) -> None:
    _course(_teacher(), "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)

    buckets = _planner_buckets(client, "?slot=wed5:GEAI1001")
    assert [b["id"] for b in buckets] == ["wed5"]
    # Intentional GET side effect: the deep-link pair is now saved.
    assert _pool_entries(student) == [{"bucket": "wed5", "code": "GEAI1001"}]

    # A later plain GET keeps showing the candidate.
    buckets = _planner_buckets(client)
    assert [b["id"] for b in buckets] == ["wed5"]
    assert buckets[0]["candidates"] == ["GEAI1001"]


def test_slot_deep_link_merges_with_persisted_entries(client) -> None:
    teacher = _teacher()
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI1002", "音樂導論", [{"day": 4, "period": 8}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI1001", "bucket": "wed5"})

    buckets = _planner_buckets(client, "?slot=thu8:GEAI1002")
    assert {b["id"] for b in buckets} == {"wed5", "thu8"}
    assert _pool_entries(student) == [
        {"bucket": "wed5", "code": "GEAI1001"},
        {"bucket": "thu8", "code": "GEAI1002"},
    ]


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
    client.post(ADD_URL, {"course_code": "GEAI1001", "bucket": "wed5"})

    course.delete()

    # Render skips the unresolvable entry...
    assert _planner_buckets(client) == []
    # ...but the GET must NOT prune it from storage.
    assert _pool_entries(student) == [{"bucket": "wed5", "code": "GEAI1001"}]

    # Re-import finished — the persisted entry renders again.
    _course(teacher, "GEAI1001", "藝術與生活", [{"day": 3, "period": 5}])
    buckets = _planner_buckets(client)
    assert [b["id"] for b in buckets] == ["wed5"]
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
