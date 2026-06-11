"""Regression tests guarding the UC-12 / UC-15 button wiring on course-detail.

These pin the fixes from the ``fix/button-wiring`` PR so a future refactor
can't silently regress:

1. The legacy ``MOCK.reviewsForCS2110`` reference must stay removed — its
   presence threw ``ReferenceError: MOCK is not defined`` at page load and
   killed every other script tag on the page (radar chart, grade chart,
   petition modal).

2. The "加入候選" button must POST to ``planner:candidate-add`` so the
   course is persisted into the candidate pool — the same pattern every
   other 加入候選 entry point uses — instead of being a no-op
   ``<button>`` with no handler or the legacy ``?slot=g1:<code>``
   deep link.

3. The "我要評分" link must point at the per-course write URL so the
   ``course_code`` is pre-filled when the student lands on the form.
"""
from __future__ import annotations

import pytest

from apps.core.models import CourseRecord, TeacherRecord

pytestmark = pytest.mark.django_db


def _seed_course() -> CourseRecord:
    teacher = TeacherRecord.objects.create(
        name="王教授",
        email="wang@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )
    return CourseRecord.objects.create(
        code="CSIE2120",
        name="演算法",
        credits=3,
        teacher=teacher,
        category="required",
        timeslots=[{"day": 3, "period": 5}],
        capacity=50,
    )


def test_course_detail_does_not_reference_dead_mock_global(client) -> None:
    course = _seed_course()
    response = client.get(f"/reviews/{course.code}/")
    html = response.content.decode("utf-8")

    # ``MOCK.reviewsForCS2110`` lived in ``static/js/mock-data.js`` which
    # was removed in PR #37. Any rendered reference to it would throw a
    # ReferenceError that aborted every other ``<script>`` on the page.
    assert "MOCK.reviewsForCS2110" not in html
    assert "MOCK.reviews" not in html


def test_add_to_candidate_button_posts_to_candidate_add(client) -> None:
    course = _seed_course()
    response = client.get(f"/reviews/{course.code}/")
    html = response.content.decode("utf-8")

    # 加入候選 POSTs to CandidateAddView, which persists the course into
    # CandidatePoolRecord and 302s back to ``next``. The legacy
    # ``?slot=g1:<code>`` deep link into PlannerView is retired.
    assert 'action="/planner/candidates/add/"' in html
    assert (
        f'<input type="hidden" name="course_code" value="{course.code}">'
        in html
    )
    assert f"/planner/?slot=g1:{course.code}" not in html
    assert "加入候選" in html


def test_rate_button_links_to_write_for_course(client) -> None:
    course = _seed_course()
    response = client.get(f"/reviews/{course.code}/")
    html = response.content.decode("utf-8")

    # 我要評分 must land on the per-course WriteReviewView so the course
    # code is pre-filled. ``write-for-course`` is the named URL in
    # ``apps.reviews.urls``.
    assert f"/reviews/write/{course.code}/" in html
    assert "我要評分" in html
