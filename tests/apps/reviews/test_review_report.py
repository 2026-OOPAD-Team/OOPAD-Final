"""B3 review report endpoint — students flag abusive reviews.

A logged-in student POSTs to the report endpoint to file one
ReviewReport per review. Duplicate reports are idempotent (no error,
"already reported"). Anonymous callers are blocked with a visible
prompt. Reporting never touches helpful votes or the petition flow.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.reviews.models import ReviewRecord, ReviewReport

pytestmark = pytest.mark.django_db


def _seed():
    teacher = TeacherRecord.objects.create(
        name="林教授", email="rep-t@ntnu.edu.tw", department="CSIE", title="教授",
    )
    student = StudentRecord.objects.create(
        student_id="rp001", name="檢舉學生", department="CSIE", grade=2,
    )
    course = CourseRecord.objects.create(
        code="CSIE2040", name="演算法", credits=3,
        teacher=teacher, category="required",
        timeslots=[{"day": 1, "period": 3}],
    )
    review = ReviewRecord.objects.create(
        course=course, author=student, semester="113-1", rating=4,
        body="abusive", teaching_quality=4, content_depth=4,
        workload=3, grading_sweetness=4,
    )
    return student, course, review


def _login(client: Client, student: StudentRecord) -> None:
    user, _ = User.objects.get_or_create(username=student.student_id)
    user.set_password("x")
    user.save()
    client.force_login(user)


def test_logged_in_student_creates_report(client):
    student, _course, review = _seed()
    _login(client, student)
    url = reverse("reviews:report", kwargs={"review_id": review.pk})
    response = client.post(url, {"reason": "不當內容"})
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["already_reported"] is False
    assert ReviewReport.objects.filter(review=review, reporter=student).count() == 1
    row = ReviewReport.objects.get(review=review, reporter=student)
    assert row.reason == "不當內容"


def test_duplicate_report_is_idempotent(client):
    student, _course, review = _seed()
    _login(client, student)
    url = reverse("reviews:report", kwargs={"review_id": review.pk})
    first = client.post(url, {"reason": "第一次"})
    assert first.json()["already_reported"] is False
    second = client.post(url, {"reason": "第二次"})
    assert second.status_code == 200
    assert second.json()["ok"] is True
    assert second.json()["already_reported"] is True
    # Still exactly one row; the first reason is preserved.
    assert ReviewReport.objects.filter(review=review, reporter=student).count() == 1
    assert ReviewReport.objects.get(review=review, reporter=student).reason == "第一次"


def test_anonymous_report_blocked(client):
    _student, _course, review = _seed()
    url = reverse("reviews:report", kwargs={"review_id": review.pk})
    response = client.post(url, {"reason": "x"})
    assert response.status_code == 403
    assert ReviewReport.objects.count() == 0


def test_report_unknown_review_404(client):
    student, _course, _review = _seed()
    _login(client, student)
    url = reverse("reviews:report", kwargs={"review_id": 999999})
    response = client.post(url, {"reason": "x"})
    assert response.status_code == 404


def test_report_button_rendered_on_course_detail(client):
    student, course, _review = _seed()
    _login(client, student)
    response = client.get(f"/reviews/{course.code}/")
    html = response.content.decode("utf-8")
    assert "report-btn" in html
    assert "檢舉" in html
