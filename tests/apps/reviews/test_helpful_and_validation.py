"""Full-review fixes: helpful endpoint, 4-dim required validation,
petition scraped-email sanitization, wanted CTA param."""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.reviews.models import ReviewRecord

pytestmark = pytest.mark.django_db


def _seed(*, teacher_email: str = "rev-t@ntnu.edu.tw"):
    teacher = TeacherRecord.objects.create(
        name="林教授", email=teacher_email, department="CSIE", title="教授",
    )
    student = StudentRecord.objects.create(
        student_id="rv001", name="評價學生", department="CSIE", grade=2,
    )
    course = CourseRecord.objects.create(
        code="CSIE2030", name="資料結構", credits=3,
        teacher=teacher, category="required",
        timeslots=[{"day": 1, "period": 3}],
    )
    return student, course


def _login(client: Client, student: StudentRecord) -> None:
    user, _ = User.objects.get_or_create(username=student.student_id)
    user.set_password("x")
    user.save()
    client.force_login(user)


def _review(course, student, **kw) -> ReviewRecord:
    defaults = {
        "semester": "113-1", "rating": 4, "body": "ok",
        "teaching_quality": 4, "content_depth": 4,
        "workload": 3, "grading_sweetness": 4,
    }
    defaults.update(kw)
    return ReviewRecord.objects.create(course=course, author=student, **defaults)


# --- 有幫助 endpoint -------------------------------------------------------


def test_helpful_increments_once_then_dedupes(client):
    student, course = _seed()
    review = _review(course, student)
    _login(client, student)
    url = reverse("reviews:helpful", kwargs={"review_id": review.pk})

    first = client.post(url)
    assert first.status_code == 200
    assert first.json() == {"ok": True, "helpful": 1, "already_voted": False}

    second = client.post(url)
    assert second.json()["already_voted"] is True
    review.refresh_from_db()
    assert review.helpful == 1  # no double count


def test_helpful_anonymous_403(client):
    student, course = _seed()
    review = _review(course, student)
    response = client.post(
        reverse("reviews:helpful", kwargs={"review_id": review.pk}),
    )
    assert response.status_code == 403
    review.refresh_from_db()
    assert review.helpful == 0


# --- 4 維必填 --------------------------------------------------------------


def test_all_zero_dimensions_rejected(client):
    student, course = _seed()
    _login(client, student)
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "rating", "semester": "113-1",
        "body": "完全沒評分",
    })
    assert response.status_code == 200
    assert "4 維評分" in response.context["form_error"]
    assert ReviewRecord.objects.count() == 0


def test_one_missing_dimension_rejected(client):
    student, course = _seed()
    _login(client, student)
    response = client.post("/reviews/write/", {
        "course_code": "CSIE2030", "mode": "rating", "semester": "113-1",
        "teaching_quality": "4", "content_depth": "4", "workload": "3",
        # grading_sweetness omitted → defaults to 0 → must reject
    })
    assert response.status_code == 200
    assert ReviewRecord.objects.count() == 0


# --- petition scraped-email 清空 -------------------------------------------


def test_petition_config_blanks_scraped_email(client):
    student, course = _seed(teacher_email="abc123def456@scraped.ntnu.edu.tw")
    _login(client, student)
    response = client.get(f"/reviews/{course.code}/")
    assert response.status_code == 200
    body = response.content.decode("utf-8")
    assert "scraped.ntnu.edu.tw" not in body


def test_petition_config_keeps_real_email(client):
    student, course = _seed(teacher_email="lin@ntnu.edu.tw")
    _login(client, student)
    response = client.get(f"/reviews/{course.code}/")
    assert "lin@ntnu.edu.tw" in response.content.decode("utf-8")


# --- wanted CTA 參數 --------------------------------------------------------


def test_wanted_cta_uses_course_param(client):
    student, course = _seed()
    _login(client, student)
    response = client.get(reverse("reviews:wanted"))
    body = response.content.decode("utf-8")
    assert "course_code=" not in body  # the old broken param name
