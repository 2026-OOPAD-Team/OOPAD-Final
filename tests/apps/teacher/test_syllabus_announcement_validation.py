"""Input validation for the UC-19 syllabus announcement endpoint.

``SyllabusView.post`` used to read ``change_type`` / ``notify_target`` /
``channels`` straight off ``request.POST`` and hand them to
``DjangoAnnouncementObserver``, which wrote them into
``SyllabusAnnouncementRecord`` with no form and no ``full_clean``.

Two consequences, both reproduced on the live site:

* ``change_type`` and ``notify_target`` are ``CharField(max_length=32)``.
  A 500-character POST returned ``302 ?published=1`` and stored 500
  characters on SQLite; on production Postgres the same POST is a
  ``DataError`` 500 and the teacher loses the announcement they just
  wrote.
* ``notify_target`` was never re-checked against its allowed set, so a
  crafted value silently changed the stamped notification audience.

Every assertion here is on the *validation layer* (the re-rendered
form's per-field errors) rather than on the database, because SQLite
ignores ``CharField.max_length`` and would never raise.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from apps.core.models import (
    CourseRecord,
    SyllabusAnnouncementRecord,
    TeacherRecord,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def teacher_record() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="周老師",
        email="syllabus@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )


@pytest.fixture(autouse=True)
def teacher_session(client, teacher_record: TeacherRecord):
    user = User.objects.create_user(
        username=teacher_record.email,
        email=teacher_record.email,
        password="testpass",
    )
    client.force_login(user)
    return user


@pytest.fixture
def course_record(teacher_record: TeacherRecord) -> CourseRecord:
    return CourseRecord.objects.create(
        code="CSIE3140",
        name="軟體工程",
        credits=3,
        teacher=teacher_record,
        category="elective",
        capacity=50,
    )


_CONTENT = "期末專題比重由 20% 調整為 30%，作業比重同步下修。"


def _syllabus_url(course: CourseRecord) -> str:
    return reverse("teacher:syllabus", kwargs={"course_code": course.code})


def _post_announcement(client, course: CourseRecord, **extra):
    """POST the announcement form with a valid baseline plus overrides."""
    data = {
        "change_type": "grading",
        "notify_target": "enrolled",
        "content": _CONTENT,
        "channels": ["app"],
        "action": "publish",
    }
    data.update(extra)
    return client.post(_syllabus_url(course), data=data)


def test_rejects_over_length_change_type(client, course_record: CourseRecord) -> None:
    """``change_type`` is ``CharField(max_length=32)``.

    A 500-char value used to redirect with ``?published=1`` and persist
    all 500 characters; on Postgres that is a ``DataError`` 500.
    """
    response = _post_announcement(client, course_record, change_type="g" * 500)
    html = response.content.decode()

    assert response.status_code == 200
    assert "change_type" in response.context["form_field_errors"]
    assert "公告資料驗證未通過" in html
    assert "公告類型：" in html
    assert not SyllabusAnnouncementRecord.objects.exists()


def test_rejects_over_length_notify_target(
    client, course_record: CourseRecord,
) -> None:
    """``notify_target`` is ``CharField(max_length=32)``."""
    response = _post_announcement(client, course_record, notify_target="e" * 500)

    assert response.status_code == 200
    assert "notify_target" in response.context["form_field_errors"]
    assert not SyllabusAnnouncementRecord.objects.exists()


def test_rejects_notify_target_outside_allowed_set(
    client, course_record: CourseRecord,
) -> None:
    """A crafted target silently changed who the notification claims to
    address; only the form's own options may be stamped on the row."""
    response = _post_announcement(client, course_record, notify_target="everyone")

    assert response.status_code == 200
    assert "notify_target" in response.context["form_field_errors"]
    assert not SyllabusAnnouncementRecord.objects.exists()


def test_rejects_change_type_outside_allowed_set(
    client, course_record: CourseRecord,
) -> None:
    """The select offers 評分方式變更 / 教材變更 only; anything else would
    render as a raw slug in both the teacher history and the student
    notification feed."""
    response = _post_announcement(client, course_record, change_type="whatever")

    assert response.status_code == 200
    assert "change_type" in response.context["form_field_errors"]
    assert not SyllabusAnnouncementRecord.objects.exists()


def test_rejects_undeliverable_channel(client, course_record: CourseRecord) -> None:
    """E-mail / calendar / course-page deliver nothing and are disabled in
    the form, so a crafted POST must not stamp their badge on the row."""
    response = _post_announcement(client, course_record, channels=["email"])

    assert response.status_code == 200
    assert "channels" in response.context["form_field_errors"]
    assert not SyllabusAnnouncementRecord.objects.exists()


def test_rejection_preserves_the_typed_announcement(
    client, course_record: CourseRecord,
) -> None:
    """The teacher must get their draft back — a rejected publish that
    empties the editor loses the text they just wrote."""
    response = _post_announcement(client, course_record, notify_target="everyone")
    html = response.content.decode()

    assert response.status_code == 200
    assert _CONTENT in html
    assert response.context["announcement_draft"] == _CONTENT


def test_rejects_empty_content_with_field_level_message(
    client, course_record: CourseRecord,
) -> None:
    response = _post_announcement(client, course_record, content="   ")
    html = response.content.decode()

    assert response.status_code == 200
    assert "content" in response.context["form_field_errors"]
    assert "公告內容不可為空白" in html
    assert not SyllabusAnnouncementRecord.objects.exists()


def test_valid_announcement_still_publishes(
    client, course_record: CourseRecord,
) -> None:
    """The happy path is unchanged: redirect with the success flag and a
    row carrying the cleaned values."""
    response = _post_announcement(client, course_record)

    assert response.status_code == 302
    assert response["Location"].endswith("?published=1")

    row = SyllabusAnnouncementRecord.objects.get(course=course_record)
    assert row.change_type == "grading"
    assert row.notify_target == "enrolled"
    assert row.content == _CONTENT
    assert row.channels == ["app"]


def test_omitted_notify_target_keeps_the_default_audience(
    client, course_record: CourseRecord,
) -> None:
    """"Field absent" has always meant "the default audience" (the old
    handler read ``POST.get("notify_target", "enrolled")``); only a
    present-but-unknown value is a crafted payload."""
    data = {
        "change_type": "material",
        "content": _CONTENT,
        "action": "publish",
    }
    response = client.post(_syllabus_url(course_record), data=data)

    assert response.status_code == 302
    row = SyllabusAnnouncementRecord.objects.get(course=course_record)
    assert row.notify_target == "enrolled"


def test_rejected_post_keeps_the_selected_options(
    client, course_record: CourseRecord,
) -> None:
    """A rejected publish must not silently reset the other selects back
    to their defaults."""
    response = _post_announcement(
        client, course_record, change_type="material", notify_target="everyone",
    )
    html = response.content.decode()

    assert response.status_code == 200
    assert '<option value="material" selected>' in html
