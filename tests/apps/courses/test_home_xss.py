"""F04 stored-XSS regression: a review body containing ``</script>`` must
not break out of the inline home-payload script block.

The home page embeds ``home_payload_json`` inside
``<script id="home-payload" type="application/json">…</script>``. The
payload's ``recent_reviews`` surface review bodies verbatim, so an
attacker who plants a review body of ``</script><script>…`` could inject
executable markup unless the serialized JSON escapes ``<``.
"""
from __future__ import annotations

import pytest

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.reviews.models import ReviewRecord

pytestmark = pytest.mark.django_db


def _seed_review_with_body(body: str) -> None:
    teacher = TeacherRecord.objects.create(
        name="林教授", email="lin@ntnu.edu.tw", department="CSIE", title="教授",
    )
    course = CourseRecord.objects.create(
        code="CSIE9001", name="測試課", credits=3, teacher=teacher,
        category="elective", timeslots=[{"day": 1, "period": 3}], capacity=40,
    )
    student = StudentRecord.objects.create(
        student_id="xss-s1", name="評論者", department="CSIE", grade=2,
    )
    ReviewRecord.objects.create(
        course=course, author=student, semester="113-1",
        rating=4, body=body, is_anonymous=True,
    )


def test_home_payload_escapes_script_close_in_review_body(client) -> None:
    _seed_review_with_body("</script><b>x")
    response = client.get("/")
    assert response.status_code == 200
    html = response.content.decode("utf-8")

    # Locate the inline JSON payload block and assert the injected close
    # tag cannot terminate it. The escaped < form is what a safe
    # serializer emits, and it is NOT a real </script> to the parser.
    start = html.index('id="home-payload"')
    end = html.index("</script>", start)
    payload_block = html[start:end]
    assert "</script>" not in payload_block
    assert "<b>" not in payload_block
    assert "\\u003c/script\\u003e" in payload_block
