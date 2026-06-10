"""Search results tail card must not contradict the empty state.

Regression for the review finding: with 0 results the single-page branch
used to render 「這就是全部不衝堂結果」 + a 調整時段 button right under the
無符合條件 empty card. The tail card now only renders when there ARE
results, and only claims 不衝堂 when the no_conflict filter is on.
"""
from __future__ import annotations

import pytest
from django.test import Client

from apps.core.models import CourseRecord, TeacherRecord

pytestmark = pytest.mark.django_db


def _seed_one_course() -> None:
    teacher = TeacherRecord.objects.create(
        name="林教授", email="tail@example.edu", department="CSIE", title="教授",
    )
    CourseRecord.objects.create(
        code="CSIE2110", name="資料結構", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 1, "period": 3}], capacity=40,
    )


def test_tail_card_hidden_when_no_results() -> None:
    _seed_one_course()
    response = Client().get("/search/?q=ZZZ_NO_SUCH_COURSE")
    content = response.content.decode()
    assert response.status_code == 200
    assert "無符合條件的課程" in content
    assert "這就是全部不衝堂結果" not in content
    assert "已顯示全部搜尋結果" not in content


def test_tail_card_copy_matches_conflict_filter_state() -> None:
    _seed_one_course()
    # Filter off → neutral copy, no 不衝堂 claim.
    plain = Client().get("/search/").content.decode()
    assert "已顯示全部搜尋結果" in plain
    assert "這就是全部不衝堂結果" not in plain
    # Filter on → the 不衝堂 wording is accurate and allowed.
    filtered = Client().get("/search/?no_conflict=1").content.decode()
    assert "這就是全部不衝堂結果" in filtered
