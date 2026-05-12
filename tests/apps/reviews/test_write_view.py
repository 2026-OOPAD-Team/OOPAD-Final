"""End-to-end tests for WriteReviewView (UC-11 / UC-13 form submission)."""
from __future__ import annotations

import pytest

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.reviews.models import ReviewRecord

pytestmark = pytest.mark.django_db


def _seed() -> CourseRecord:
    teacher = TeacherRecord.objects.create(
        name="林教授", email="lin@ntnu.edu.tw", department="CSIE", title="教授",
    )
    StudentRecord.objects.create(
        student_id="s001", name="黃以謙", department="CSIE", grade=2,
    )
    return CourseRecord.objects.create(
        code="CSIE2030", name="資料結構", credits=3,
        teacher=teacher, category="required",
        timeslots=[{"day": 1, "period": 3}],
    )


# ---------------------------------------------------------------------------
# GET behaviour
# ---------------------------------------------------------------------------


def test_get_with_course_code_pulls_course_into_context(client) -> None:
    _seed()
    response = client.get("/reviews/write/CSIE2030/")
    assert response.status_code == 200
    assert response.context["course"].code == "CSIE2030"
    assert response.context["mode"] == "rating"


def test_get_default_mode_is_rating(client) -> None:
    _seed()
    response = client.get("/reviews/write/?course=CSIE2030")
    assert response.context["mode"] == "rating"


def test_get_can_switch_to_structured_mode(client) -> None:
    _seed()
    response = client.get("/reviews/write/CSIE2030/?mode=structured")
    assert response.context["mode"] == "structured"


# ---------------------------------------------------------------------------
# POST — UC-11 4-dim rating
# ---------------------------------------------------------------------------


def test_post_rating_creates_review_record(client) -> None:
    _seed()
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
    _seed()
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "rating", "semester": "113-1",
        "teaching_quality": "7",  # invalid
        "content_depth": "4", "workload": "3", "grading_sweetness": "4",
    })
    assert response.status_code == 200
    assert "teaching_quality" in response.context["form_error"]
    assert ReviewRecord.objects.count() == 0


def test_post_rating_with_missing_semester_rerenders_with_error(client) -> None:
    _seed()
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "rating", "semester": "",
        "teaching_quality": "4", "content_depth": "4",
        "workload": "3", "grading_sweetness": "4",
    })
    assert response.status_code == 200
    assert "semester" in response.context["form_error"]


def test_post_with_unknown_course_returns_404(client) -> None:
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
    _seed()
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
    _seed()
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "structured", "semester": "113-1",
        "teaching_quality": "4", "content_depth": "4",
        "workload": "3", "grading_sweetness": "4",
        "section_verdict": "短",  # below the 20-char minimum
    })
    assert response.status_code == 200
    assert "verdict" in response.context["form_error"]
    assert ReviewRecord.objects.count() == 0
