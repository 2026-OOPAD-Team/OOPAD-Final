"""End-to-end tests for WriteReviewView (UC-11 / UC-13 form submission)."""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.reviews.models import ReviewRecord

pytestmark = pytest.mark.django_db


def _seed(client=None) -> CourseRecord:
    teacher = TeacherRecord.objects.create(
        name="林教授", email="lin@ntnu.edu.tw", department="CSIE", title="教授",
    )
    StudentRecord.objects.create(
        student_id="s001", name="黃以謙", department="CSIE", grade=2,
    )
    # WriteReviewView now requires authentication. When the caller hands
    # us a test client we transparently log it in as the seeded student
    # so the existing assertions don't have to repeat the boilerplate.
    if client is not None:
        user, _ = User.objects.get_or_create(username="s001")
        user.set_password("x")
        user.save()
        client.force_login(user)
    return CourseRecord.objects.create(
        code="CSIE2030", name="資料結構", credits=3,
        teacher=teacher, category="required",
        timeslots=[{"day": 1, "period": 3}],
    )


# ---------------------------------------------------------------------------
# GET behaviour
# ---------------------------------------------------------------------------


def test_get_with_course_code_pulls_course_into_context(client) -> None:
    _seed(client)
    response = client.get("/reviews/write/CSIE2030/")
    assert response.status_code == 200
    assert response.context["course"].code == "CSIE2030"
    assert response.context["mode"] == "rating"


def test_get_default_mode_is_rating(client) -> None:
    _seed(client)
    response = client.get("/reviews/write/?course=CSIE2030")
    assert response.context["mode"] == "rating"


def test_get_can_switch_to_structured_mode(client) -> None:
    _seed(client)
    response = client.get("/reviews/write/CSIE2030/?mode=structured")
    assert response.context["mode"] == "structured"


# ---------------------------------------------------------------------------
# POST — UC-11 4-dim rating
# ---------------------------------------------------------------------------


def test_post_rating_creates_review_record(client) -> None:
    _seed(client)
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "rating", "semester": "113-1",
        "teaching_quality": "4", "content_depth": "5",
        "workload": "3", "grading_sweetness": "4",
        "body": "解釋清楚，作業量適中。",
    })
    assert response.status_code == 302
    assert response.url == "/reviews/CSIE2030/"
    record = ReviewRecord.objects.get()
    assert record.teaching_quality == 4
    assert record.content_depth == 5
    assert record.workload == 3
    assert record.grading_sweetness == 4
    assert record.body == "解釋清楚，作業量適中。"
    assert record.sections == {}  # UC-11 rating leaves sections empty
    assert record.rating == 4  # (4+5+3+4)/4 = 4 (rounded half-up)


def test_post_rating_with_out_of_range_score_rerenders_with_error(client) -> None:
    _seed(client)
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "rating", "semester": "113-1",
        "teaching_quality": "7",  # invalid
        "content_depth": "4", "workload": "3", "grading_sweetness": "4",
    })
    assert response.status_code == 200
    assert "teaching_quality" in response.context["form_error"]
    assert ReviewRecord.objects.count() == 0


def test_post_rating_with_missing_semester_rerenders_with_error(client) -> None:
    _seed(client)
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "rating", "semester": "",
        "teaching_quality": "4", "content_depth": "4",
        "workload": "3", "grading_sweetness": "4",
    })
    assert response.status_code == 200
    assert "semester" in response.context["form_error"]


def test_post_with_unknown_course_returns_404(client) -> None:
    # Authenticated student attempts to POST against a code that doesn't
    # exist in the catalog — the view must 404 cleanly (no silent 200 on
    # a broken form).
    _seed(client)
    response = client.post("/reviews/write/", {
        "course_code": "NOPE9999", "mode": "rating", "semester": "113-1",
        "teaching_quality": "4", "content_depth": "4",
        "workload": "3", "grading_sweetness": "4",
    })
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# POST — UC-13 structured review
# ---------------------------------------------------------------------------


def test_post_structured_creates_record_with_sections(client) -> None:
    _seed(client)
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "structured", "semester": "113-1",
        "teaching_quality": "5", "content_depth": "5",
        "workload": "3", "grading_sweetness": "4",
        "section_content": "從 array 講到 RBT。",
        "section_teaching": "板書清楚。",
        "section_material": "課本 CRLR 第 3 版。",
        "section_homework": "每週一次 programming。",
        "section_grade": "HW 30 / 期中 30 / 期末 35 / 出席 5。",
        "section_verdict": "整體推薦，給分中等，重觀念輕計算，作業適中可以消化。",
    })
    assert response.status_code == 302
    record = ReviewRecord.objects.get()
    assert record.sections["content"].startswith("從 array")
    assert "推薦" in record.sections["verdict"]
    # body should fall back to the verdict for plain-text search/display.
    assert "推薦" in record.body


def test_post_structured_with_short_verdict_rerenders_with_error(client) -> None:
    _seed(client)
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "structured", "semester": "113-1",
        "teaching_quality": "4", "content_depth": "4",
        "workload": "3", "grading_sweetness": "4",
        "section_verdict": "短",  # below the 20-char minimum
    })
    assert response.status_code == 200
    assert "verdict" in response.context["form_error"]
    assert ReviewRecord.objects.count() == 0


# ---------------------------------------------------------------------------
# Auth gate — anonymous visitors must be bounced to /login/, and a bogus
# course code must 404 even on GET (no more "200 with broken form").
# ---------------------------------------------------------------------------


def test_get_anonymous_redirects_to_login(client) -> None:
    _seed()
    response = client.get("/reviews/write/CSIE2030/")
    assert response.status_code == 302
    assert "/login/" in response.url


def test_get_with_unknown_course_returns_404(client) -> None:
    _seed(client)
    response = client.get("/reviews/write/NOPE9999/")
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Self-review block — a teacher must not be able to review their own
# course (self-promotion vector). Guards both the GET render and the POST.
# ---------------------------------------------------------------------------


def _login_as_course_teacher(client) -> CourseRecord:
    """Seed CSIE2030 (taught by lin@ntnu.edu.tw) and log the client in
    AS that teacher, so the self-review guard should fire."""
    course = _seed()  # creates the teacher + course, no client login
    user, _ = User.objects.get_or_create(username="lin@ntnu.edu.tw")
    user.set_password("x")
    user.is_staff = True
    user.save()
    client.force_login(user)
    return course


def test_teacher_get_own_course_is_blocked(client) -> None:
    _login_as_course_teacher(client)
    response = client.get("/reviews/write/CSIE2030/")
    assert response.status_code == 200
    assert response.context["self_review_blocked"] is True
    assert "無法替自己授課的課程撰寫評價" in response.context["form_error"]


def test_teacher_post_own_course_creates_no_record(client) -> None:
    _login_as_course_teacher(client)
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "rating", "semester": "113-1",
        "teaching_quality": "5", "content_depth": "5",
        "workload": "1", "grading_sweetness": "5",
        "body": "自己的課給自己五星。",
    })
    assert response.status_code == 200
    assert "無法替自己授課的課程撰寫評價" in response.context["form_error"]
    assert ReviewRecord.objects.count() == 0


def test_student_reviewing_others_course_is_not_blocked(client) -> None:
    """The guard must only fire for the owning teacher — a normal
    student reviewing the same course is unaffected."""
    _seed(client)  # logs in as student s001
    response = client.get("/reviews/write/CSIE2030/")
    assert response.status_code == 200
    assert response.context.get("self_review_blocked") is False
