"""P12 / P14 — semester validation and duplicate-review protection.

P12: ``ReviewRecord.semester`` is ``CharField(max_length=16)``. Postgres
enforces that; SQLite does not. A student typing a natural-language
semester ("113學年度第一學期（大二上）") used to reach ``INSERT`` and blow
up with a DataError, losing the 4 dimension scores and the six prose
sections. The form must reject it before the write and re-render with
everything already typed.

P14: WriteReviewView had no duplicate protection, so re-posting the same
payload produced one extra ReviewRecord per click and inflated every
rating aggregate (course detail sample_size, feed card review_count,
which is also the feed's primary sort key).
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.reviews.models import ReviewRecord
from domain.reviews.course_rating import SEMESTER_RE

pytestmark = pytest.mark.django_db

# 17 characters — over the 16-char column, and exactly the kind of thing
# a student types when the placeholder is only a hint. Postgres counts
# characters (not bytes) for varchar, so this is the real overflow
# threshold; SQLite stores it happily either way.
OVERLONG_SEMESTER = "113學年度第一學期（大二上學期）"


def _seed(client=None) -> tuple[StudentRecord, CourseRecord]:
    teacher = TeacherRecord.objects.create(
        name="林教授", email="dup-t@ntnu.edu.tw", department="CSIE", title="教授",
    )
    student = StudentRecord.objects.create(
        student_id="dup001", name="黃以謙", department="CSIE", grade=2,
    )
    course = CourseRecord.objects.create(
        code="CSIE2030", name="資料結構", credits=3,
        teacher=teacher, category="required",
        timeslots=[{"day": 1, "period": 3}],
    )
    if client is not None:
        user, _ = User.objects.get_or_create(username="dup001")
        user.set_password("x")
        user.save()
        client.force_login(user)
    return student, course


# ---------------------------------------------------------------------------
# P12 — semester must be validated before it reaches the DB
# ---------------------------------------------------------------------------


def test_overlong_semester_never_reaches_the_database(client) -> None:
    _seed(client)
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "rating",
        "semester": OVERLONG_SEMESTER,
        "teaching_quality": "4", "content_depth": "5",
        "workload": "3", "grading_sweetness": "4",
        "body": "解釋清楚，作業量適中。",
    })
    assert response.status_code == 200
    assert ReviewRecord.objects.count() == 0
    assert response.context["semester_error"]


def test_overlong_semester_rerender_preserves_rating_form(client) -> None:
    _seed(client)
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "rating",
        "semester": OVERLONG_SEMESTER,
        "teaching_quality": "4", "content_depth": "5",
        "workload": "3", "grading_sweetness": "4",
        "body": "解釋清楚，作業量適中。",
    })
    assert response.status_code == 200
    context = response.context
    # The bad value is echoed back so the student can edit it in place.
    assert context["semester_value"] == OVERLONG_SEMESTER
    assert context["body_value"] == "解釋清楚，作業量適中。"
    selected = {dim["name"]: dim["selected"] for dim in context["dim_meta"]}
    assert selected == {
        "teaching_quality": "4", "content_depth": "5",
        "workload": "3", "grading_sweetness": "4",
    }


def test_overlong_semester_rerender_preserves_six_sections(client) -> None:
    _seed(client)
    sections = {
        "section_content": "從 array 講到 RBT。",
        "section_teaching": "板書清楚。",
        "section_material": "課本 CLRS 第 3 版。",
        "section_homework": "每週一次 programming。",
        "section_grade": "HW 30 / 期中 30 / 期末 35 / 出席 5。",
        "section_verdict": "整體推薦，給分中等，重觀念輕計算，作業適中可以消化。",
    }
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "structured",
        "semester": OVERLONG_SEMESTER,
        "teaching_quality": "5", "content_depth": "5",
        "workload": "3", "grading_sweetness": "4",
        **sections,
    })
    assert response.status_code == 200
    assert ReviewRecord.objects.count() == 0
    echoed = {
        f"section_{item['key']}": item["value"]
        for item in response.context["section_meta"]
    }
    assert echoed == sections


def test_semester_error_is_rendered_next_to_the_field(client) -> None:
    _seed(client)
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "rating",
        "semester": OVERLONG_SEMESTER,
        "teaching_quality": "4", "content_depth": "4",
        "workload": "3", "grading_sweetness": "4",
    })
    html = response.content.decode()
    assert 'class="field-error"' in html
    assert "3 碼學年度" in html
    assert 'aria-invalid="true"' in html


def test_semester_input_carries_maxlength(client) -> None:
    _seed(client)
    response = client.get("/reviews/write/CSIE2030/")
    html = response.content.decode()
    assert 'name="semester"' in html
    assert 'maxlength="16"' in html


def test_accepted_semester_can_never_overflow_the_column() -> None:
    """SQLite ignores ``max_length``, so a green write test proves nothing
    about Postgres. Pin the guarantee on the accepting pattern instead:
    everything ``SEMESTER_RE`` lets through fits the 16-char column."""
    max_length = ReviewRecord._meta.get_field("semester").max_length
    assert max_length == 16
    for year in ("000", "113", "114", "999"):
        for term in ("1", "2", "3"):
            value = f"{year}-{term}"
            assert SEMESTER_RE.match(value), value
            assert len(value) <= max_length
    assert SEMESTER_RE.match(OVERLONG_SEMESTER) is None
    assert len(OVERLONG_SEMESTER) > max_length


def test_wellformed_semester_still_accepted(client) -> None:
    _seed(client)
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "rating", "semester": "113-1",
        "teaching_quality": "4", "content_depth": "5",
        "workload": "3", "grading_sweetness": "4",
    })
    assert response.status_code == 302
    assert ReviewRecord.objects.get().semester == "113-1"


# ---------------------------------------------------------------------------
# P14 — a repeat submission updates the existing row
# ---------------------------------------------------------------------------


def _payload(**overrides) -> dict:
    payload = {
        "course_code": "CSIE2030", "mode": "rating", "semester": "113-1",
        "teaching_quality": "4", "content_depth": "4",
        "workload": "3", "grading_sweetness": "4",
        "body": "第一次送出。",
    }
    payload.update(overrides)
    return payload


def test_repeat_submission_leaves_exactly_one_row(client) -> None:
    _seed(client)
    for _ in range(10):
        response = client.post("/reviews/write/", _payload())
        assert response.status_code == 302
    assert ReviewRecord.objects.count() == 1


def test_repeat_submission_reflects_the_newer_values(client) -> None:
    _seed(client)
    client.post("/reviews/write/", _payload())
    client.post("/reviews/write/", _payload(
        teaching_quality="2", content_depth="2",
        workload="5", grading_sweetness="1",
        body="改觀了，第二次送出。",
    ))
    record = ReviewRecord.objects.get()
    assert record.teaching_quality == 2
    assert record.content_depth == 2
    assert record.workload == 5
    assert record.grading_sweetness == 1
    assert record.body == "改觀了，第二次送出。"
    assert record.rating == 3  # (2+2+5+1+2)//4


def test_repeat_submission_keeps_course_sample_size_at_one(client) -> None:
    _seed(client)
    for _ in range(10):
        client.post("/reviews/write/", _payload())
    detail = client.get("/reviews/CSIE2030/")
    assert detail.context["rating_aggregate"]["sample_size"] == 1
    assert detail.context["review_count"] == 1


def test_repeat_submission_keeps_feed_review_count_at_one(client) -> None:
    _seed(client)
    for _ in range(10):
        client.post("/reviews/write/", _payload())
    feed = client.get("/reviews/")
    cards = {card["code"]: card for card in feed.context["cards"]}
    assert cards["CSIE2030"]["review_count"] == 1


def test_repeat_structured_submission_replaces_the_sections(client) -> None:
    _seed(client)
    base = {
        "course_code": "CSIE2030", "mode": "structured", "semester": "113-1",
        "teaching_quality": "5", "content_depth": "5",
        "workload": "3", "grading_sweetness": "4",
    }
    client.post("/reviews/write/", {
        **base,
        "section_verdict": "整體推薦，給分中等，重觀念輕計算，作業適中可以消化。",
    })
    client.post("/reviews/write/", {
        **base,
        "section_verdict": "補充一下，期末專題比想像中重，請預留時間規劃。",
    })
    record = ReviewRecord.objects.get()
    assert "期末專題" in record.sections["verdict"]
    assert "整體推薦" not in record.sections["verdict"]


def test_semester_hopping_by_one_author_still_leaves_one_row(client) -> None:
    """The dedup key is (course, author) — the semester box is not part of it.

    Keying on the semester left the guard fully bypassable: the box is
    free text validated only against a format regex, so one author
    cycling it minted one fresh row per value. Retaking a course is rare
    enough that updating the single review is the right trade; the last
    submission wins, semester field included.
    """
    _seed(client)
    for semester in ("113-1", "113-2", "114-1"):
        response = client.post("/reviews/write/", _payload(semester=semester))
        assert response.status_code == 302
    assert ReviewRecord.objects.count() == 1
    assert ReviewRecord.objects.get().semester == "114-1"


def test_semester_hopping_cannot_inflate_the_feed_ranking(client) -> None:
    _seed(client)
    for year in (111, 112, 113, 114):
        for term in (1, 2, 3):
            client.post("/reviews/write/", _payload(semester=f"{year}-{term}"))

    detail = client.get("/reviews/CSIE2030/")
    assert detail.context["rating_aggregate"]["sample_size"] == 1
    feed = client.get("/reviews/")
    cards = {card["code"]: card for card in feed.context["cards"]}
    # ``review_count`` is the feed's primary sort key, so an inflated
    # count is a ranking exploit, not just a cosmetic number.
    assert cards["CSIE2030"]["review_count"] == 1


def test_semester_change_keeps_moderation_and_helpful_votes(client) -> None:
    _seed(client)
    client.post("/reviews/write/", _payload(semester="113-1"))
    ReviewRecord.objects.update(is_hidden=True, helpful=7)

    client.post("/reviews/write/", _payload(
        semester="114-2", body="換個學期再送一次。",
    ))
    record = ReviewRecord.objects.get()
    assert record.is_hidden is True
    assert record.helpful == 7
    assert record.semester == "114-2"
    assert record.body == "換個學期再送一次。"


def test_another_author_can_still_add_their_own_review(client) -> None:
    _, course = _seed(client)
    client.post("/reviews/write/", _payload())

    StudentRecord.objects.create(
        student_id="dup002", name="第二位學生", department="CSIE", grade=3,
    )
    other, _ = User.objects.get_or_create(username="dup002")
    other.set_password("x")
    other.save()
    client.force_login(other)
    client.post("/reviews/write/", _payload(body="另一位學生的評價。"))

    assert ReviewRecord.objects.filter(course=course).count() == 2


def test_repeat_submission_does_not_unhide_a_moderated_review(client) -> None:
    _seed(client)
    client.post("/reviews/write/", _payload())
    ReviewRecord.objects.update(is_hidden=True)

    client.post("/reviews/write/", _payload(body="偷偷改內容。"))
    record = ReviewRecord.objects.get()
    assert record.is_hidden is True
    assert record.body == "偷偷改內容。"


# ---------------------------------------------------------------------------
# Semester pattern — ASCII digits only, and no trailing newline
# ---------------------------------------------------------------------------

# ``\d`` is Unicode-aware, so every one of these used to pass as a
# *distinct* semester. On the reviews side that hands the dedup key a
# limitless alphabet; on the planner side it mints transcript rows that
# never compare equal to ``apps.core.semester.CODE``.
NON_ASCII_SEMESTERS = (
    "１１３-1",  # full-width digits
    "١١٣-1",  # Arabic-Indic digits
    "۱۱۳-1",  # extended Arabic-Indic digits
    "113-１",  # full-width term
)


@pytest.mark.parametrize("value", NON_ASCII_SEMESTERS)
def test_non_ascii_digit_semester_is_rejected_by_the_pattern(value: str) -> None:
    assert SEMESTER_RE.match(value) is None


def test_semester_pattern_rejects_a_trailing_newline() -> None:
    # ``$`` matches just before a final newline; ``\Z`` does not.
    assert SEMESTER_RE.match("113-1\n") is None


@pytest.mark.parametrize("value", NON_ASCII_SEMESTERS)
def test_non_ascii_digit_semester_never_reaches_the_database(
    client, value: str,
) -> None:
    _seed(client)
    response = client.post("/reviews/write/", _payload(semester=value))
    assert response.status_code == 200
    assert ReviewRecord.objects.count() == 0
    assert response.context["semester_error"]


def test_planner_and_reviews_share_one_semester_pattern() -> None:
    """Two copies of the same regex is how the Unicode hole survived a
    round of hardening on the reviews side only. Pin them together."""
    from apps.planner.views import RecordsView
    from domain.reviews.course_rating import SEMESTER_PATTERN

    assert RecordsView.SEMESTER_RE == SEMESTER_PATTERN
    assert SEMESTER_RE.pattern == SEMESTER_PATTERN


# ---------------------------------------------------------------------------
# created_label must track the last rewrite, not the first submission
# ---------------------------------------------------------------------------


def _today_label() -> str:
    today = timezone.localdate()
    return f"{today.year} 年 {today.month} 月 {today.day} 日"


def test_new_review_is_stamped_with_todays_date(client) -> None:
    _seed(client)
    client.post("/reviews/write/", _payload())
    record = ReviewRecord.objects.get()
    assert record.created_label == _today_label()
    max_length = ReviewRecord._meta.get_field("created_label").max_length
    assert len(record.created_label) <= max_length


def test_rewritten_review_shows_the_updated_date(client) -> None:
    _seed(client)
    client.post("/reviews/write/", _payload())
    # Stand in for a review written months ago and rewritten today.
    ReviewRecord.objects.update(created_label="去年")

    client.post("/reviews/write/", _payload(body="幾個月後回來改寫。"))
    record = ReviewRecord.objects.get()
    assert record.created_label == _today_label()


def test_course_detail_renders_the_refreshed_date(client) -> None:
    _seed(client)
    client.post("/reviews/write/", _payload())
    ReviewRecord.objects.update(created_label="去年")
    client.post("/reviews/write/", _payload(body="幾個月後回來改寫。"))

    html = client.get("/reviews/CSIE2030/").content.decode()
    assert _today_label() in html
    assert "去年" not in html


def test_submit_button_is_disabled_while_the_request_is_in_flight(client) -> None:
    _seed(client)
    response = client.get("/reviews/write/CSIE2030/")
    html = response.content.decode()
    assert 'id="submit-review-btn"' in html
    # The inline guard must actually disable the button on submit, not
    # merely relabel it — otherwise a double click still posts twice.
    assert "submitBtn.disabled = true" in html
