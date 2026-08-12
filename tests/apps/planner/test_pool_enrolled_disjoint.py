"""候選池與本學期已選課程必須互斥 — every entrance, not just 直接選課.

``_drop_from_candidate_pool`` closed the 直接選課 half of the invariant
(see ``test_enroll_pool_sync``), but the same enrolment write is reachable
from two more places:

- ``ApplyVersionView`` (套用方案) — the canonical UC-3 tail: add
  candidates, generate a combination, save it, apply it. It called
  ``_write_enrolled`` without purging, so every applied course stayed in
  ``CandidatePoolRecord`` while ENROLLED. The React planner filters
  enrolled codes out of the visible chips, so the leftover entry renders
  no chip and therefore no 移除 button, yet it still consumes one of the
  ``MAX_POOL_COURSES`` slots — a full pool then refuses new candidates
  with 候選池已達 12 門課上限 and nothing in the UI can free the slot.
- ``CandidateAddView`` (加入候選池) — the other direction: it accepted a
  course the student is already enrolled in this term, minting exactly
  the same invisible slot-consuming entry.
- ``CandidateBatchAddView`` (批次加入候選 / F26 加入候選池) — the same
  acceptance, once per posted code, and reported as 已加入 while the chip
  never appears.
- ``PlannerView``'s ``?slot=`` deep link — a plain GET that writes. The
  graduation 套用建議排課 link lands the student on exactly that URL, so
  every reload or Back navigation re-pools whatever 直接選課 just enrolled
  and purged.

These tests pin every direction of the one invariant.
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core import semester as current_semester
from apps.core.models import (
    CourseOffering,
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.planner.candidate_groups import MAX_POOL_COURSES
from apps.planner.models import CandidatePoolRecord

pytestmark = pytest.mark.django_db

ADD_URL = "/planner/candidates/add/"
BATCH_ADD_URL = "/planner/candidates/batch-add/"
ENROLL_URL = "/planner/enroll/"


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授", email="disjoint@example.edu", department="CSIE",
        title="教授",
    )


def _course(teacher, code, name, timeslots) -> CourseRecord:
    course = CourseRecord.objects.create(
        code=code, name=name, credits=3, teacher=teacher,
        category="elective", timeslots=timeslots, capacity=40,
    )
    # F16 offered-this-term gate — every course here must be enrollable.
    CourseOffering.objects.create(
        school=course.school,
        year=current_semester.YEAR,
        term=current_semester.TERM,
        serial_number=course.code,
        course_code=course.code,
        name=course.name,
        credits=course.credits,
        category=course.category,
    )
    return course


def _student_logged_in(client: Client) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="dj001", name="候補學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def _pool_record(student: StudentRecord) -> CandidatePoolRecord | None:
    return CandidatePoolRecord.objects.filter(student=student).first()


def _pool_codes(student: StudentRecord) -> list[str]:
    record = _pool_record(student)
    return [e["code"] for e in (record.entries if record else [])]


def _pool_group_ids(student: StudentRecord) -> list[str]:
    record = _pool_record(student)
    return [g["id"] for g in (record.groups if record else [])]


def _enrolled_codes(student: StudentRecord) -> set[str]:
    return set(
        StudentCourseEnrollmentRecord.objects.filter(
            student=student,
            semester=current_semester.CODE,
            status=StudentCourseEnrollmentRecord.Status.ENROLLED,
        ).values_list("course__code", flat=True)
    )


def _enrollment(
    student: StudentRecord, course: CourseRecord, status: str,
    semester: str | None = None,
) -> StudentCourseEnrollmentRecord:
    return StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course,
        semester=semester or current_semester.CODE, status=status,
    )


def _save_version(client: Client, codes: list[str]) -> str:
    """Persist a combination through the real 儲存方案 endpoint."""
    response = client.post(
        reverse("planner:version-save"),
        data=json.dumps({"name": "方案 1", "course_codes": codes}),
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    return response.json()["version_id"]


def _apply(client: Client, version_id: str):
    return client.post(f"/planner/{version_id}/apply/")


def _banner(response, key: str) -> str:
    """Read a redirect banner param back out of a 302 Location."""
    query = parse_qs(urlparse(response["Location"]).query)
    return (query.get(key) or [""])[0]


# --- 套用方案 must purge what it enrolls ---------------------------------


def test_apply_plan_purges_applied_courses_from_the_pool(client):
    teacher = _teacher()
    _course(teacher, "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI2002", "音樂導論", [{"day": 4, "period": 8}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI2001"})
    client.post(ADD_URL, {"course_code": "GEAI2002"})
    version_id = _save_version(client, ["GEAI2001"])

    assert _apply(client, version_id).status_code == 302

    assert _enrolled_codes(student) == {"GEAI2001"}
    # The applied course left the pool; the untouched candidate stayed, and
    # the group its departure drained is reclaimed with it.
    assert _pool_codes(student) == ["GEAI2002"]
    assert len(_pool_group_ids(student)) == 1


def test_applying_a_plan_frees_the_pool_slot_it_occupied(client):
    """The 12-course cap must not be held by an applied (invisible) entry."""
    teacher = _teacher()
    for i in range(MAX_POOL_COURSES):
        _course(
            teacher, f"DJP{i:04d}", f"候選課 {i}",
            [{"day": 1 + i % 5, "period": 1 + i // 5}],
        )
    _course(teacher, "DJEXTRA1", "額外課程", [{"day": 5, "period": 9}])
    student = _student_logged_in(client)
    for i in range(MAX_POOL_COURSES):
        client.post(ADD_URL, {"course_code": f"DJP{i:04d}"})
    assert len(_pool_codes(student)) == MAX_POOL_COURSES
    version_id = _save_version(client, ["DJP0000"])

    assert _apply(client, version_id).status_code == 302
    response = client.post(ADD_URL, {"course_code": "DJEXTRA1"})

    assert response.status_code == 302
    assert _banner(response, "candidate_added") == "DJEXTRA1"
    assert "DJEXTRA1" in _pool_codes(student)
    assert len(_pool_codes(student)) == MAX_POOL_COURSES


def test_apply_purges_a_plan_course_already_enrolled(client):
    """The 已選過 skip path reconciles a stale pool entry too."""
    course = _course(
        _teacher(), "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}],
    )
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI2001"})
    _enrollment(
        student, course, StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    version_id = _save_version(client, ["GEAI2001"])

    assert _apply(client, version_id).status_code == 302

    assert _pool_codes(student) == []


def test_apply_purge_reclaims_a_named_group_it_drains(client):
    """A named group left with no courses must not survive as a ghost."""
    teacher = _teacher()
    _course(teacher, "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI2002", "音樂導論", [{"day": 4, "period": 8}])
    student = _student_logged_in(client)
    CandidatePoolRecord.objects.create(
        student=student,
        entries=[
            {"bucket": "gA", "code": "GEAI2001"},
            {"bucket": "gB", "code": "GEAI2002"},
        ],
        groups=[
            {"id": "gA", "name": "通識備選", "order": 0},
            {"id": "gB", "name": "體育備選", "order": 1},
        ],
    )
    version_id = _save_version(client, ["GEAI2001"])

    assert _apply(client, version_id).status_code == 302

    record = _pool_record(student)
    assert [e["code"] for e in record.entries] == ["GEAI2002"]
    assert [g["id"] for g in record.groups] == ["gB"]
    # No entry may reference a group that no longer exists.
    assert {e["bucket"] for e in record.entries} <= {
        g["id"] for g in record.groups
    }


def test_apply_keeps_a_rejected_plan_course_in_the_pool(client):
    """A course the apply run refused is still a live candidate."""
    teacher = _teacher()
    anchor = _course(teacher, "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI2003", "衝堂課", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    client.post(ADD_URL, {"course_code": "GEAI2003"})
    _enrollment(
        student, anchor, StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    version_id = _save_version(client, ["GEAI2003"])

    assert _apply(client, version_id).status_code == 302

    assert _enrolled_codes(student) == {"GEAI2001"}
    assert _pool_codes(student) == ["GEAI2003"]


def test_apply_without_a_pool_does_not_create_one(client):
    _course(_teacher(), "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    version_id = _save_version(client, ["GEAI2001"])

    assert _apply(client, version_id).status_code == 302

    assert not CandidatePoolRecord.objects.filter(student=student).exists()


# --- 加入候選池 must refuse what is already enrolled ---------------------


def test_candidate_add_refuses_a_course_enrolled_this_term(client):
    course = _course(
        _teacher(), "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}],
    )
    student = _student_logged_in(client)
    _enrollment(
        student, course, StudentCourseEnrollmentRecord.Status.ENROLLED,
    )

    response = client.post(ADD_URL, {"course_code": "GEAI2001"})

    assert response.status_code == 302
    message = _banner(response, "candidate_error")
    assert "GEAI2001" in message
    assert "已在本學期課表中" in message
    assert _pool_codes(student) == []


def test_candidate_add_refusal_is_a_409_for_json_callers(client):
    course = _course(
        _teacher(), "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}],
    )
    student = _student_logged_in(client)
    _enrollment(
        student, course, StudentCourseEnrollmentRecord.Status.ENROLLED,
    )

    response = client.post(
        ADD_URL,
        data=json.dumps({"course_code": "GEAI2001"}),
        content_type="application/json",
    )

    assert response.status_code == 409
    body = response.json()
    assert body["ok"] is False
    assert "已在本學期課表中" in body["error"]
    assert not CandidatePoolRecord.objects.filter(student=student).exists()


def test_refused_enrolled_course_does_not_consume_a_pool_slot(client):
    teacher = _teacher()
    for i in range(MAX_POOL_COURSES - 1):
        _course(
            teacher, f"DJP{i:04d}", f"候選課 {i}",
            [{"day": 1 + i % 5, "period": 1 + i // 5}],
        )
    enrolled = _course(teacher, "DJENR001", "已選課程", [{"day": 5, "period": 9}])
    _course(teacher, "DJEXTRA1", "額外課程", [{"day": 5, "period": 10}])
    student = _student_logged_in(client)
    for i in range(MAX_POOL_COURSES - 1):
        client.post(ADD_URL, {"course_code": f"DJP{i:04d}"})
    _enrollment(
        student, enrolled, StudentCourseEnrollmentRecord.Status.ENROLLED,
    )

    refused = client.post(ADD_URL, {"course_code": "DJENR001"})
    accepted = client.post(ADD_URL, {"course_code": "DJEXTRA1"})

    assert "已在本學期課表中" in _banner(refused, "candidate_error")
    # The refusal wrote nothing, so the last free slot is still available.
    assert _banner(accepted, "candidate_added") == "DJEXTRA1"
    assert "DJENR001" not in _pool_codes(student)
    assert len(_pool_codes(student)) == MAX_POOL_COURSES
    assert len(_pool_group_ids(student)) == MAX_POOL_COURSES


def test_candidate_add_allows_a_course_enrolled_in_another_term(client):
    course = _course(
        _teacher(), "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}],
    )
    student = _student_logged_in(client)
    _enrollment(
        student, course, StudentCourseEnrollmentRecord.Status.ENROLLED,
        semester="100-1",
    )

    response = client.post(ADD_URL, {"course_code": "GEAI2001"})

    assert _banner(response, "candidate_added") == "GEAI2001"
    assert _pool_codes(student) == ["GEAI2001"]


def test_candidate_add_allows_a_course_dropped_this_term(client):
    course = _course(
        _teacher(), "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}],
    )
    student = _student_logged_in(client)
    _enrollment(
        student, course, StudentCourseEnrollmentRecord.Status.DROPPED,
    )

    response = client.post(ADD_URL, {"course_code": "GEAI2001"})

    assert _banner(response, "candidate_added") == "GEAI2001"
    assert _pool_codes(student) == ["GEAI2001"]


def test_candidate_add_refuses_a_planned_course_this_term(client):
    """PLANNED is on this term's schedule, so the pool must refuse it.

    The client hides every code in ``payload.enrolled_codes`` — PLANNED
    and ENROLLED alike — from the visible chips, so a pooled PLANNED
    course renders no chip, has no 移除 button and still eats one of the
    ``MAX_POOL_COURSES`` slots.
    """
    course = _course(
        _teacher(), "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}],
    )
    student = _student_logged_in(client)
    _enrollment(
        student, course, StudentCourseEnrollmentRecord.Status.PLANNED,
    )

    response = client.post(ADD_URL, {"course_code": "GEAI2001"})

    assert "已在本學期課表中" in _banner(response, "candidate_error")
    assert _pool_codes(student) == []


# --- 批次加入候選 must refuse what is already enrolled -------------------


def _post_json_batch(client: Client, codes: list[str]):
    return client.post(
        BATCH_ADD_URL,
        data=json.dumps({"course_codes": codes}),
        content_type="application/json",
    )


def test_batch_add_reports_an_enrolled_course_as_skipped_enrolled(client):
    """The F26 加入候選池 button posts a whole future-semester column, which
    may name a course the student already took this term."""
    teacher = _teacher()
    enrolled = _course(teacher, "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI2002", "音樂導論", [{"day": 4, "period": 8}])
    student = _student_logged_in(client)
    _enrollment(
        student, enrolled, StudentCourseEnrollmentRecord.Status.ENROLLED,
    )

    response = _post_json_batch(client, ["GEAI2001", "GEAI2002"])

    assert response.status_code == 200, response.content
    body = response.json()
    assert body["ok"] is True
    # The enrolled course is reported in its OWN bucket — never as added.
    assert body["added"] == ["GEAI2002"]
    assert body["skipped_enrolled"] == ["GEAI2001"]
    assert body["skipped_exists"] == []
    assert body["skipped_full"] == []
    assert body["unknown"] == []
    assert _pool_codes(student) == ["GEAI2002"]


def test_batch_add_enrolled_course_does_not_consume_a_pool_slot(client):
    """A batch-pooled enrolled course would eat one of the 12 slots with no
    chip, and therefore no 移除 button, to reclaim it."""
    teacher = _teacher()
    for i in range(MAX_POOL_COURSES - 1):
        _course(
            teacher, f"DJB{i:04d}", f"候選課 {i}",
            [{"day": 1 + i % 5, "period": 1 + i // 5}],
        )
    enrolled = _course(teacher, "DJBENR01", "已選課程", [{"day": 5, "period": 9}])
    _course(teacher, "DJBEXTRA", "額外課程", [{"day": 5, "period": 10}])
    student = _student_logged_in(client)
    _enrollment(
        student, enrolled, StudentCourseEnrollmentRecord.Status.ENROLLED,
    )

    batch = [f"DJB{i:04d}" for i in range(MAX_POOL_COURSES - 1)]
    batch.append("DJBENR01")
    first = _post_json_batch(client, batch)
    second = _post_json_batch(client, ["DJBEXTRA"])

    assert first.json()["skipped_enrolled"] == ["DJBENR01"]
    # The 12th slot was still free for a real candidate.
    assert second.json()["added"] == ["DJBEXTRA"]
    assert "DJBENR01" not in _pool_codes(student)
    assert len(_pool_codes(student)) == MAX_POOL_COURSES
    assert len(_pool_group_ids(student)) == MAX_POOL_COURSES


def test_batch_add_form_banner_counts_the_enrolled_skip(client):
    teacher = _teacher()
    enrolled = _course(teacher, "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI2002", "音樂導論", [{"day": 4, "period": 8}])
    student = _student_logged_in(client)
    _enrollment(
        student, enrolled, StudentCourseEnrollmentRecord.Status.ENROLLED,
    )

    response = client.post(
        BATCH_ADD_URL, {"course_code": ["GEAI2001", "GEAI2002"]},
    )

    assert response.status_code == 302
    assert _banner(response, "candidate_batch_added") == "1"
    assert _banner(response, "candidate_batch_skipped") == "1"
    assert _pool_codes(student) == ["GEAI2002"]


def test_batch_add_allows_a_course_enrolled_in_another_term(client):
    """Only THIS term's enrolment blocks pooling — see CandidateAddView."""
    course = _course(
        _teacher(), "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}],
    )
    student = _student_logged_in(client)
    _enrollment(
        student, course, StudentCourseEnrollmentRecord.Status.ENROLLED,
        semester="100-1",
    )

    response = _post_json_batch(client, ["GEAI2001"])

    assert response.json()["added"] == ["GEAI2001"]
    assert response.json()["skipped_enrolled"] == []
    assert _pool_codes(student) == ["GEAI2001"]


# --- ?slot= deep link must refuse what is already enrolled ---------------


def _deep_link(client: Client, pairs: list[tuple[str, str]]):
    query = "&".join(f"slot={label}:{code}" for label, code in pairs)
    return client.get(f"/planner/?{query}")


def test_deep_link_does_not_pool_a_course_enrolled_this_term(client):
    course = _course(
        _teacher(), "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}],
    )
    student = _student_logged_in(client)
    _enrollment(
        student, course, StudentCourseEnrollmentRecord.Status.ENROLLED,
    )

    response = _deep_link(client, [("建議1", "GEAI2001")])

    assert response.status_code == 200
    assert _pool_codes(student) == []
    # Nothing was written at all — not even an empty pool row.
    assert not CandidatePoolRecord.objects.filter(student=student).exists()


def test_deep_link_still_pools_a_course_not_enrolled_this_term(client):
    teacher = _teacher()
    enrolled = _course(teacher, "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}])
    _course(teacher, "GEAI2002", "音樂導論", [{"day": 4, "period": 8}])
    student = _student_logged_in(client)
    _enrollment(
        student, enrolled, StudentCourseEnrollmentRecord.Status.ENROLLED,
    )

    _deep_link(client, [("建議1", "GEAI2001"), ("建議2", "GEAI2002")])

    assert _pool_codes(student) == ["GEAI2002"]
    assert len(_pool_group_ids(student)) == 1


def test_reloading_the_deep_link_after_enrolling_does_not_repool(client):
    """The graduation 套用建議排課 flow: land on ?slot=…, 直接選課 purges the
    pool, then a reload or Back navigation hits the same URL again."""
    _course(_teacher(), "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}])
    student = _student_logged_in(client)
    _deep_link(client, [("建議1", "GEAI2001")])
    assert _pool_codes(student) == ["GEAI2001"]

    assert client.post(ENROLL_URL, {"course_code": "GEAI2001"}).status_code == 302
    assert _enrolled_codes(student) == {"GEAI2001"}
    assert _pool_codes(student) == []

    _deep_link(client, [("建議1", "GEAI2001")])

    assert _pool_codes(student) == []
    assert _pool_group_ids(student) == []


def test_deep_link_ghost_entry_does_not_eat_a_candidate_slot(client):
    """With the ghost present only 11 of 12 real candidates fit."""
    teacher = _teacher()
    enrolled = _course(teacher, "DJDENR01", "已選課程", [{"day": 5, "period": 9}])
    for i in range(MAX_POOL_COURSES):
        _course(
            teacher, f"DJD{i:04d}", f"候選課 {i}",
            [{"day": 1 + i % 5, "period": 1 + i // 5}],
        )
    student = _student_logged_in(client)
    _enrollment(
        student, enrolled, StudentCourseEnrollmentRecord.Status.ENROLLED,
    )

    _deep_link(client, [("建議1", "DJDENR01")])
    for i in range(MAX_POOL_COURSES):
        client.post(ADD_URL, {"course_code": f"DJD{i:04d}"})

    codes = _pool_codes(student)
    assert "DJDENR01" not in codes
    assert len(codes) == MAX_POOL_COURSES


def test_deep_link_allows_a_course_dropped_this_term(client):
    course = _course(
        _teacher(), "GEAI2001", "藝術與生活", [{"day": 3, "period": 5}],
    )
    student = _student_logged_in(client)
    _enrollment(
        student, course, StudentCourseEnrollmentRecord.Status.DROPPED,
    )

    _deep_link(client, [("建議1", "GEAI2001")])

    assert _pool_codes(student) == ["GEAI2001"]


# --- both batch-add clients must read the new outcome bucket -------------
#
# ``skipped_enrolled`` is worthless if a client keeps summarising only the
# three older buckets: the student would be told "已加入 N 門" for a course
# that was refused. There is no JS runtime in this suite, so these pin the
# marker strings in each client the way ``test_planner_bundle_sync`` pins
# the hand-maintained React bundle pair.


def test_batch_add_page_reports_the_enrolled_skip(client):
    """templates/planner/batch_add.html — F23 multi-select feedback."""
    response = client.get("/planner/batch-add/")

    content = response.content.decode("utf-8")
    assert "skipped_enrolled" in content
    assert "已在本學期課表" in content


def test_future_planner_js_reports_the_enrolled_skip():
    """static/js/future-planner.js — the F26 加入候選池 column button."""
    source = (
        Path(__file__).resolve().parents[3]
        / "static" / "js" / "future-planner.js"
    ).read_text(encoding="utf-8")

    assert "skipped_enrolled" in source
    assert "已在本學期課表" in source
