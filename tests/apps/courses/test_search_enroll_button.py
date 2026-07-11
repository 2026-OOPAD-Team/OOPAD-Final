"""UC-1 → UC-2/UC-3 bridge: search result cards carry action buttons.

直接選課 POSTs to the shared /planner/enroll/ endpoint (covered by
tests/apps/planner/test_enroll.py); 加入候選 POSTs to the persisted
candidate-pool endpoint (covered by
tests/apps/planner/test_candidate_pool.py). These tests pin the markup
contract the inline script and the round-trip redirect depend on.
"""
from __future__ import annotations

from urllib.parse import parse_qsl, urlsplit

import pytest
from django.test import Client

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.planner.models import CandidatePoolRecord

pytestmark = pytest.mark.django_db


def _seed_course() -> CourseRecord:
    teacher = TeacherRecord.objects.create(
        name="林教授", email="sb@example.edu", department="CSIE", title="教授",
    )
    return CourseRecord.objects.create(
        code="CSU0018", name="演算法", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 2, "period": 3}], capacity=40,
    )


def test_result_card_has_enroll_button_and_detail_link() -> None:
    _seed_course()
    content = Client().get("/search/").content.decode()
    # Enroll wiring contract for the inline script.
    assert 'data-enroll-url="/planner/enroll/"' in content
    assert 'data-enroll-code="CSU0018"' in content
    assert "直接選課" in content
    # The card still links through to the course detail page.
    assert 'href="/reviews/CSU0018/"' in content


def test_result_card_has_candidate_add_form() -> None:
    """加入候選 wiring: the whole search layout is one page-wide GET
    <form>, so the POST form renders OUTSIDE it and the card's button
    targets it via the HTML5 form="" attribute. The hidden next field
    carries the CURRENT url including its query string so filters and
    page survive the redirect round-trip."""
    _seed_course()
    content = Client().get("/search/", {"page": "1"}).content.decode()
    assert 'action="/planner/candidates/add/"' in content
    assert 'name="course_code" value="CSU0018"' in content
    assert "加入候選" in content
    # Button ↔ out-of-line form association.
    assert 'form="candidate-add-CSU0018"' in content
    assert 'id="candidate-add-CSU0018"' in content
    # next preserves the originating URL, query string included.
    assert 'name="next" value="/search/?page=1"' in content


def test_candidate_form_post_redirects_back_with_filters() -> None:
    """POSTing the card's form data adds to the pool and 302s back to
    the originating search URL — filters intact, single ``?``, banner
    param appended."""
    _seed_course()
    # Under pytest the endpoint resolves the first seeded student.
    StudentRecord.objects.create(
        student_id="sb001", name="搜尋學生", department="CSIE", grade=2,
    )
    response = Client().post(
        "/planner/candidates/add/",
        {"course_code": "CSU0018", "next": "/search/?category=required&page=2"},
    )
    assert response.status_code == 302
    location = response["Location"]
    assert urlsplit(location).path == "/search/"
    assert location.count("?") == 1
    query = dict(parse_qsl(urlsplit(location).query))
    assert query["category"] == "required"
    assert query["page"] == "2"
    assert query["candidate_added"] == "CSU0018"
    record = CandidatePoolRecord.objects.get()
    # New semantics: the added course lands in its own generated group, so
    # assert on the code plus the one-group-per-course invariant rather than
    # the retired shared "g1" bucket.
    assert "CSU0018" in [e["code"] for e in record.entries]
    assert len(record.groups) == 1


def test_candidate_next_strips_banner_params() -> None:
    """A second add after a banner round-trip must not re-embed the
    previous redirect's one-shot params: the rendered next field and the
    pagination querystring both drop candidate_added / candidate_error,
    otherwise the banner sticks across pagination and repeat adds."""
    _seed_course()
    response = Client().get(
        "/search/",
        {
            "page": "1",
            "candidate_added": "CSU0018",
            "candidate_error": "未知課程代碼: NOSUCH",
        },
    )
    assert response.context["candidate_next"] == "/search/?page=1"
    assert "candidate_added" not in response.context["page_querystring"]
    assert "candidate_error" not in response.context["page_querystring"]
    content = response.content.decode()
    assert 'name="next" value="/search/?page=1"' in content


def test_candidate_next_without_other_params_is_bare_path() -> None:
    """When the banner params are the ONLY query, next collapses to the
    bare path (no trailing ``?``)."""
    _seed_course()
    response = Client().get("/search/", {"candidate_added": "CSU0018"})
    assert response.context["candidate_next"] == "/search/"
    assert 'name="next" value="/search/"' in response.content.decode()


def test_search_page_renders_candidate_banners() -> None:
    _seed_course()
    client = Client()
    content = client.get(
        "/search/", {"candidate_added": "CSU0018"},
    ).content.decode()
    assert "已將 CSU0018 加入候選池" in content
    assert 'href="/planner/"' in content
    content = client.get(
        "/search/", {"candidate_error": "未知課程代碼: NOSUCH"},
    ).content.decode()
    assert "未知課程代碼: NOSUCH" in content
