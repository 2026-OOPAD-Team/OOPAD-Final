"""The write form must show the review it is about to overwrite.

The duplicate-review fix keyed the persister on (course, author), so a
second submission now rewrites the author's existing row instead of
appending a new one. The form was never updated to match: it still
rendered blank on GET and still said 送出評價, so an author who came back
to "add" a review silently replaced the one they already had, and a
rating-mode submit blanked the six structured sections that mode never
shows.

These tests pin the write page to the state it is actually in: prefilled
from the existing review, labelled as an edit, and unable to destroy
prose the active mode does not own.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.reviews.models import ReviewRecord

pytestmark = pytest.mark.django_db

LONG_BODY = (
    "第一週到期中都在講遞迴與攤還分析，助教課會補證明細節；"
    "期末專題要自己挑題目，建議提早找組員，寫這段花了我十分鐘。"
)

SECTIONS = {
    "section_content": "從 array 一路講到紅黑樹，證明寫得很完整。",
    "section_teaching": "板書清楚，會停下來問問題。",
    "section_material": "課本用 CLRS 第 3 版，另外發講義。",
    "section_homework": "每週一次 programming，兩次紙筆作業。",
    "section_grade": "HW 30 / 期中 30 / 期末 35 / 出席 5。",
    "section_verdict": "整體推薦，給分中等，重觀念輕計算，作業適中可以消化。",
}


def _seed(client=None, *, student_id: str = "pf001") -> CourseRecord:
    teacher = TeacherRecord.objects.create(
        name="林教授", email="prefill-t@ntnu.edu.tw", department="CSIE",
        title="教授",
    )
    StudentRecord.objects.create(
        student_id=student_id, name="黃以謙", department="CSIE", grade=2,
    )
    if client is not None:
        user, _ = User.objects.get_or_create(username=student_id)
        user.set_password("x")
        user.save()
        client.force_login(user)
    return CourseRecord.objects.create(
        code="CSIE2030", name="資料結構", credits=3,
        teacher=teacher, category="required",
        timeslots=[{"day": 1, "period": 3}],
    )


def _rating_payload(**overrides) -> dict:
    payload = {
        "course_code": "CSIE2030", "mode": "rating", "semester": "113-1",
        "teaching_quality": "4", "content_depth": "5",
        "workload": "3", "grading_sweetness": "4",
        "body": LONG_BODY,
    }
    payload.update(overrides)
    return payload


def _structured_payload(**overrides) -> dict:
    payload = {
        "course_code": "CSIE2030", "mode": "structured", "semester": "113-1",
        "teaching_quality": "5", "content_depth": "5",
        "workload": "3", "grading_sweetness": "4",
        **SECTIONS,
    }
    payload.update(overrides)
    return payload


# ---------------------------------------------------------------------------
# GET must show what is already on file
# ---------------------------------------------------------------------------


def test_get_prefills_the_authors_existing_rating_review(client) -> None:
    _seed(client)
    client.post("/reviews/write/", _rating_payload())

    response = client.get("/reviews/write/CSIE2030/")
    assert response.status_code == 200
    context = response.context
    assert context["semester_value"] == "113-1"
    assert context["body_value"] == LONG_BODY
    selected = {dim["name"]: dim["selected"] for dim in context["dim_meta"]}
    assert selected == {
        "teaching_quality": "4", "content_depth": "5",
        "workload": "3", "grading_sweetness": "4",
    }


def test_get_renders_the_existing_body_in_the_textarea(client) -> None:
    _seed(client)
    client.post("/reviews/write/", _rating_payload())

    html = client.get("/reviews/write/CSIE2030/").content.decode()
    assert "寫這段花了我十分鐘" in html


def test_get_prefills_the_six_structured_sections(client) -> None:
    _seed(client)
    client.post("/reviews/write/", _structured_payload())

    response = client.get("/reviews/write/CSIE2030/")
    echoed = {
        f"section_{item['key']}": item["value"]
        for item in response.context["section_meta"]
    }
    assert echoed == SECTIONS


def test_get_opens_in_structured_mode_when_the_review_has_sections(client) -> None:
    """Defaulting to the rating tab would hide the six sections behind a
    tab the author never opens, which is exactly how they got wiped."""
    _seed(client)
    client.post("/reviews/write/", _structured_payload())

    response = client.get("/reviews/write/CSIE2030/")
    assert response.context["mode"] == "structured"


def test_explicit_mode_query_still_wins_over_the_derived_mode(client) -> None:
    _seed(client)
    client.post("/reviews/write/", _structured_payload())

    response = client.get("/reviews/write/CSIE2030/?mode=rating")
    assert response.context["mode"] == "rating"


def test_get_tells_the_author_they_are_editing_not_writing(client) -> None:
    _seed(client)
    client.post("/reviews/write/", _rating_payload())

    response = client.get("/reviews/write/CSIE2030/")
    assert response.context["existing_review"] is not None
    html = response.content.decode()
    assert "已經評價過這門課" in html
    assert "更新評價" in html
    assert "送出評價" not in html


def test_get_without_an_existing_review_still_renders_a_blank_form(client) -> None:
    _seed(client)
    response = client.get("/reviews/write/CSIE2030/")
    assert response.context["existing_review"] is None
    assert response.context["body_value"] == ""
    assert all(dim["selected"] == "" for dim in response.context["dim_meta"])
    assert all(item["value"] == "" for item in response.context["section_meta"])
    html = response.content.decode()
    assert "送出評價" in html
    assert "已經評價過這門課" not in html


def test_another_authors_review_never_prefills_my_form(client) -> None:
    course = _seed(client)
    other = StudentRecord.objects.create(
        student_id="pf002", name="第二位學生", department="CSIE", grade=3,
    )
    ReviewRecord.objects.create(
        course=course, author=other, semester="112-2", rating=5,
        body="別人的評價內容。", teaching_quality=5, content_depth=5,
        workload=1, grading_sweetness=5,
    )

    response = client.get("/reviews/write/CSIE2030/")
    assert response.context["existing_review"] is None
    assert response.context["body_value"] == ""


# ---------------------------------------------------------------------------
# The cross-mode wipe: a rating submit must not delete structured prose
# ---------------------------------------------------------------------------


def test_rating_submit_does_not_wipe_the_structured_sections(client) -> None:
    """The verifier's case: six prose sections replaced by ``{}`` because a
    CourseRating carries no sections and the persister rewrites the row."""
    _seed(client)
    client.post("/reviews/write/", _structured_payload())
    assert ReviewRecord.objects.get().sections["content"]

    response = client.post("/reviews/write/", _rating_payload(
        body="回來只改分數。",
    ))
    assert response.status_code == 302
    record = ReviewRecord.objects.get()
    assert record.sections["content"] == SECTIONS["section_content"]
    assert record.sections["verdict"] == SECTIONS["section_verdict"]
    assert record.teaching_quality == 4
    assert record.body == "回來只改分數。"


def test_rating_submit_from_the_prefilled_form_keeps_the_sections(client) -> None:
    """The real browser round-trip: both panes live in one form, so the
    hidden structured textareas post their prefilled values back."""
    _seed(client)
    client.post("/reviews/write/", _structured_payload())

    client.post("/reviews/write/", _rating_payload(
        body="回來只改分數。", **SECTIONS,
    ))
    record = ReviewRecord.objects.get()
    assert record.sections == {
        key.removeprefix("section_"): value for key, value in SECTIONS.items()
    }


def test_rating_submit_ignores_unvalidated_section_text_from_the_post(
    client,
) -> None:
    """Rating mode carries the stored sections, it does not accept posted
    ones. Only ``mode=structured`` runs section text through
    ``StructuredReview.validate`` (verdict length, per-section size cap),
    so honouring these fields here would be an unvalidated write path into
    the same JSON column. The rating pane states that sections are kept
    as-is and points at the tab that edits them."""
    _seed(client)
    client.post("/reviews/write/", _structured_payload())

    client.post("/reviews/write/", _rating_payload(
        body="回來只改分數。",
        **{**SECTIONS, "section_material": "改" * 5000, "section_verdict": "短"},
    ))
    record = ReviewRecord.objects.get()
    assert record.sections["material"] == SECTIONS["section_material"]
    assert record.sections["verdict"] == SECTIONS["section_verdict"]


def test_rating_submit_never_mints_sections_on_a_plain_review(client) -> None:
    """A first-time author typing in the hidden structured pane and
    submitting from the rating tab must not publish a structured review
    that skipped the 20-char verdict rule."""
    _seed(client)
    client.post("/reviews/write/", _rating_payload(section_verdict="短"))
    assert ReviewRecord.objects.get().sections == {}


def test_rating_mode_warns_that_structured_prose_is_kept(client) -> None:
    _seed(client)
    client.post("/reviews/write/", _structured_payload())

    html = client.get("/reviews/write/CSIE2030/?mode=rating").content.decode()
    assert "結構化心得" in html
    assert "會保留" in html


def test_structured_mode_can_still_clear_a_section(client) -> None:
    """Sections stay editable in the mode that owns them, so preserving
    them from the rating tab is not a one-way door."""
    _seed(client)
    client.post("/reviews/write/", _structured_payload())

    client.post("/reviews/write/", _structured_payload(section_material=""))
    record = ReviewRecord.objects.get()
    assert record.sections["material"] == ""
    assert record.sections["content"] == SECTIONS["section_content"]


def test_rating_submit_without_an_existing_review_leaves_sections_empty(
    client,
) -> None:
    _seed(client)
    client.post("/reviews/write/", _rating_payload())
    assert ReviewRecord.objects.get().sections == {}


# ---------------------------------------------------------------------------
# A validation bounce must keep echoing what the user typed, not the row
# ---------------------------------------------------------------------------


def test_validation_bounce_echoes_the_post_not_the_stored_review(client) -> None:
    _seed(client)
    client.post("/reviews/write/", _rating_payload())

    response = client.post("/reviews/write/", _rating_payload(
        semester="113學年度第一學期（大二上學期）",
        body="這次打到一半就被擋下來。",
    ))
    assert response.status_code == 200
    assert response.context["body_value"] == "這次打到一半就被擋下來。"
    assert response.context["semester_value"] == "113學年度第一學期（大二上學期）"
