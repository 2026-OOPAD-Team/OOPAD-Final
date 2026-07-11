"""F27 / F29a — UC-10 空堂推薦卡 gains the shared 加入候選 action.

The recommendation cards are rendered client-side from the JSON payload,
but the candidate-add POST forms are server-rendered (one per
recommendation) so the JS button can target them via the HTML5 form=""
attribute — the same out-of-line pattern the search cards use. These
tests pin that wiring and the redirect-banner feedback, and confirm a
logged-in student can build a CandidatePoolRecord through the shared
endpoint from this surface.
"""
from __future__ import annotations

from urllib.parse import parse_qsl, urlsplit

import pytest
from django.test import Client

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.planner.models import CandidatePoolRecord

pytestmark = pytest.mark.django_db


def _seed_recommendable_ge_course() -> None:
    teacher = TeacherRecord.objects.create(
        name="通識教授", email="ge-rec@ntnu.edu.tw",
        department="GE", title="教授",
    )
    CourseRecord.objects.create(
        code="GE1001", name="通識選讀", credits=2, teacher=teacher,
        category="ge", timeslots=[{"day": 2, "period": 3}], capacity=50,
    )
    # Seeded student with no enrollments → all slots free → the ge course
    # is a conflict-free recommendation.
    StudentRecord.objects.create(
        student_id="s700", name="空堂同學", department="CSIE", grade=2,
    )


def test_empty_slots_recommendation_has_candidate_add_form() -> None:
    _seed_recommendable_ge_course()
    content = Client().get("/planner/empty-slots/").content.decode()
    # Server-rendered out-of-line POST form for the recommended course.
    assert 'action="/planner/candidates/add/"' in content
    assert 'id="candidate-add-GE1001"' in content
    assert 'name="course_code" value="GE1001"' in content
    assert 'name="next"' in content
    # The cards are built client-side, so the button that targets each
    # form-by-id lives in the inline JS template, not the static markup.
    assert 'form="candidate-add-${codeAttr}"' in content
    assert "加入候選" in content


def test_empty_slots_page_renders_candidate_banner() -> None:
    _seed_recommendable_ge_course()
    content = Client().get(
        "/planner/empty-slots/", {"candidate_added": "GE1001"},
    ).content.decode()
    assert "已將 GE1001 加入候選池" in content


def test_candidate_add_from_empty_slots_next_creates_record() -> None:
    """Submitting the card form (next = empty-slots URL) persists the pool
    row and 302s back to the empty-slots page with the banner param."""
    _seed_recommendable_ge_course()
    response = Client().post(
        "/planner/candidates/add/",
        {"course_code": "GE1001", "next": "/planner/empty-slots/"},
    )
    assert response.status_code == 302
    location = response["Location"]
    assert urlsplit(location).path == "/planner/empty-slots/"
    query = dict(parse_qsl(urlsplit(location).query))
    assert query["candidate_added"] == "GE1001"
    record = CandidatePoolRecord.objects.get()
    # New semantics: one generated group per added course (no shared "g1").
    assert "GE1001" in [e["code"] for e in record.entries]
    assert len(record.groups) == 1
