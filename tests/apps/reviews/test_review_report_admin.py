"""B3 moderation via Django Admin — hide / restore actions on
ReviewRecord and a registered ReviewReport list.
"""
from __future__ import annotations

import pytest
from django.contrib.admin.sites import site
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.reviews.admin import ReviewRecordAdmin
from apps.reviews.models import ReviewRecord, ReviewReport

pytestmark = pytest.mark.django_db


def _admin_request():
    request = RequestFactory().post("/admin/")
    request.session = {}
    request._messages = FallbackStorage(request)
    return request


def _seed_review(*, hidden: bool = False) -> ReviewRecord:
    teacher = TeacherRecord.objects.create(
        name="王教授", email="adm-t@ntnu.edu.tw", department="CSIE", title="教授",
    )
    student = StudentRecord.objects.create(
        student_id="ad001", name="學生", department="CSIE", grade=2,
    )
    course = CourseRecord.objects.create(
        code="CSIE2060", name="離散數學", credits=3,
        teacher=teacher, category="required",
        timeslots=[{"day": 1, "period": 3}],
    )
    return ReviewRecord.objects.create(
        course=course, author=student, semester="113-1", rating=3,
        body="content", teaching_quality=3, content_depth=3,
        workload=3, grading_sweetness=3, is_hidden=hidden,
    )


def test_reviewreport_registered_in_admin():
    assert ReviewReport in site._registry


def test_admin_hide_action_hides_selected():
    review = _seed_review(hidden=False)
    admin = ReviewRecordAdmin(ReviewRecord, site)
    qs = ReviewRecord.objects.filter(pk=review.pk)
    admin.hide_reviews(_admin_request(), qs)
    review.refresh_from_db()
    assert review.is_hidden is True


def test_admin_unhide_action_restores_selected():
    review = _seed_review(hidden=True)
    admin = ReviewRecordAdmin(ReviewRecord, site)
    qs = ReviewRecord.objects.filter(pk=review.pk)
    admin.unhide_reviews(_admin_request(), qs)
    review.refresh_from_db()
    assert review.is_hidden is False


def test_reviewrecord_admin_exposes_is_hidden_and_actions():
    admin = ReviewRecordAdmin(ReviewRecord, site)
    assert "is_hidden" in admin.list_display
    assert "hide_reviews" in admin.actions
    assert "unhide_reviews" in admin.actions
