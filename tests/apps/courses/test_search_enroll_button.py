"""UC-1 → UC-2 bridge: search result cards carry a 直接選課 button.

The button POSTs to the shared /planner/enroll/ endpoint (covered by
tests/apps/planner/test_enroll.py); these tests pin the markup contract
the inline script depends on.
"""
from __future__ import annotations

import pytest
from django.test import Client

from apps.core.models import CourseRecord, TeacherRecord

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
