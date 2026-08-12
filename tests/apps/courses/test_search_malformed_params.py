"""UC-1 ``/search/`` must survive malformed query-string values (P23).

The credit dropdown only ever emits integers, but the parameter is part
of the shareable URL and users (and crawlers) do hand-edit it. The
strategy chain used to call ``int()`` on the raw value, so
``/search/?credits=abc`` raised ValueError and returned a 500 instead of
an ordinary result page.
"""
from __future__ import annotations

import pytest
from django.urls import reverse

from apps.core.models import CourseRecord, TeacherRecord

pytestmark = pytest.mark.django_db


@pytest.fixture
def catalog():
    teacher = TeacherRecord.objects.create(
        name="張教授", email="zhang@ntnu.edu.tw", department="CSIE", title="副教授",
    )
    three = CourseRecord.objects.create(
        code="CSU0001", name="資料結構", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 1, "period": 3}], capacity=60,
    )
    two = CourseRecord.objects.create(
        code="CSU0002", name="線性代數", credits=2, teacher=teacher,
        category="elective", timeslots=[{"day": 2, "period": 5}], capacity=60,
    )
    return [three, two]


@pytest.mark.parametrize("bad_credits", ["abc", "3.0", "3;drop", " ", "1e3"])
def test_malformed_credits_renders_a_normal_page(client, catalog, bad_credits):
    """A junk ``credits`` value degrades to "no credit filter", not a 500."""
    response = client.get(reverse("courses:search"), {"credits": bad_credits})

    assert response.status_code == 200
    assert {c.code for c in response.context["results"]} == {"CSU0001", "CSU0002"}


def test_valid_credits_still_filters(client, catalog):
    """Regression guard: the working path keeps working."""
    response = client.get(reverse("courses:search"), {"credits": "3"})

    assert response.status_code == 200
    assert [c.code for c in response.context["results"]] == ["CSU0001"]
