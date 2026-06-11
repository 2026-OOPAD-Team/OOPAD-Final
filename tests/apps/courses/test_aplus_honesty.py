"""A+ rate honesty — cards say 無資料 instead of a fabricated 0%.

Every card used to render "A+率: 0%" when no GradeDistributionRecord
existed (tester screenshots), which reads as "nobody got an A+" rather
than "no data". ``course_to_card_dict`` now keeps ``None`` distinct
from a real 0 via ``a_plus_known``.
"""
from __future__ import annotations

import pytest
from django.urls import reverse

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.core.services import course_record_to_domain
from apps.courses.views import course_to_card_dict
from apps.reviews.models import GradeDistributionRecord

pytestmark = pytest.mark.django_db


@pytest.fixture
def course_record():
    teacher = TeacherRecord.objects.create(
        name="王教授", email="ap@example.edu", department="MISC", title="教授",
    )
    StudentRecord.objects.create(
        student_id="ap001", name="誠實學生", department="CSIE", grade=2,
    )
    return CourseRecord.objects.create(
        code="HON0001", name="誠實顯示概論", credits=2, teacher=teacher,
        category="ge", timeslots=[{"day": 1, "period": 3}], capacity=50,
    )


def test_card_distinguishes_unknown_from_zero(course_record) -> None:
    course = course_record_to_domain(course_record)
    unknown = course_to_card_dict(course, a_plus_pct=None)
    assert unknown["a_plus_known"] is False
    assert unknown["show_aplus_badge"] is False

    real_zero = course_to_card_dict(course, a_plus_pct=0)
    assert real_zero["a_plus_known"] is True
    assert real_zero["a_plus_pct"] == 0

    high = course_to_card_dict(course, a_plus_pct=45)
    assert high["show_aplus_badge"] is True


def test_nl_card_renders_no_data_label(client, course_record, monkeypatch):
    monkeypatch.setenv("DJANGO_NL_PROVIDER", "rules")
    response = client.get(reverse("courses:search-nl"), {"q": "誠實顯示"})
    content = response.content.decode("utf-8")
    assert "A+率: 無資料" in content
    assert "A+率: 0%" not in content

    row = GradeDistributionRecord.objects.create(
        course=course_record, year="113-1",
        a_plus_rate=0.0, a_rate=0.4, b_rate=0.4, c_or_lower_rate=0.2,
    )
    response = client.get(reverse("courses:search-nl"), {"q": "誠實顯示"})
    content = response.content.decode("utf-8")
    # A REAL 0% (grade data exists) still renders as 0%.
    assert "A+率: 0%" in content

    # Fraction-scale rows (the model convention) must reach the card as
    # percent — 0.42 means 42%, not int(0.42) == 0.
    row.a_plus_rate = 0.42
    row.save(update_fields=["a_plus_rate"])
    response = client.get(reverse("courses:search-nl"), {"q": "誠實顯示"})
    content = response.content.decode("utf-8")
    assert "A+率: 42%" in content
