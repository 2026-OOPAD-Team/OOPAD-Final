"""Smoke tests for UC-15 CourseDetailView (apps.reviews).

Verify that the view:
- Looks up real CourseRecord / StudentRecord rows (no mock fixtures)
- Renders 200 with the petition modal embedded
- Exposes a valid JSON config block consumable by static/js/petition.js
"""
from __future__ import annotations

import json
import re

import pytest

from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.reviews.models import GradeDistributionRecord

pytestmark = pytest.mark.django_db


def _seed_course_and_student() -> tuple[CourseRecord, StudentRecord]:
    teacher = TeacherRecord.objects.create(
        name="林教授",
        email="lin@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )
    course = CourseRecord.objects.create(
        code="CSIE3110",
        name="作業系統",
        credits=3,
        teacher=teacher,
        category="required",
        timeslots=[{"day": 2, "period": 3}, {"day": 2, "period": 4}],
        capacity=60,
        classroom="工程一館 E1-101",
    )
    student = StudentRecord.objects.create(
        student_id="s001",
        name="黃以謙",
        department="CSIE",
        grade=2,
    )
    return course, student


def test_course_detail_view_returns_200_with_real_course(client) -> None:
    course, _ = _seed_course_and_student()
    response = client.get(f"/reviews/{course.code}/")
    assert response.status_code == 200
    assert response.context["course"].code == "CSIE3110"
    assert response.context["course"].name == "作業系統"


def test_course_detail_view_returns_404_for_unknown_code(client) -> None:
    response = client.get("/reviews/NOPE9999/")
    assert response.status_code == 404


def test_course_detail_view_counts_live_enrollments(client) -> None:
    course, student = _seed_course_and_student()
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course,
        semester="2026-1",
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    response = client.get(f"/reviews/{course.code}/")
    assert response.status_code == 200
    # 1 ENROLLED row → enrolled_count == 1, capacity == 60 (from fixture).
    assert response.context["enrolled_count"] == 1


def test_course_detail_view_drops_dropped_enrollments(client) -> None:
    course, student = _seed_course_and_student()
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course,
        semester="2026-1",
        status=StudentCourseEnrollmentRecord.Status.DROPPED,
    )
    response = client.get(f"/reviews/{course.code}/")
    # DROPPED rows must not inflate the displayed enrollment count.
    assert response.context["enrolled_count"] == 0


def test_petition_config_is_valid_json_with_teacher_email(client) -> None:
    course, _ = _seed_course_and_student()
    response = client.get(f"/reviews/{course.code}/")
    html = response.content.decode("utf-8")

    # json_script renders <script id="petition-config" type="application/json">...</script>
    match = re.search(
        r'<script id="petition-config" type="application/json">(.+?)</script>',
        html,
        flags=re.DOTALL,
    )
    assert match, "petition-config <script> block not found in rendered HTML"
    config = json.loads(match.group(1))
    assert config["modalId"] == "petitionModal"
    assert config["data"]["teacherEmail"] == "lin@ntnu.edu.tw"
    assert config["data"]["courseCode"] == "CSIE3110"
    assert config["data"]["courseName"] == "作業系統"
    # 5 predefined templates (the EmailTemplateGenerator default set).
    assert len(response.context["templates"]) == 5


def test_petition_config_prefills_student_when_present(client) -> None:
    course, _ = _seed_course_and_student()
    response = client.get(f"/reviews/{course.code}/")
    config_block = re.search(
        r'<script id="petition-config" type="application/json">(.+?)</script>',
        response.content.decode("utf-8"),
        flags=re.DOTALL,
    ).group(1)
    config = json.loads(config_block)
    assert config["data"]["studentName"] == "黃以謙"
    assert config["data"]["studentId"] == "s001"
    assert config["data"]["studentDept"] == "CSIE"


def test_timeslots_display_humanised(client) -> None:
    course, _ = _seed_course_and_student()
    response = client.get(f"/reviews/{course.code}/")
    # Timeslots [(day=2, period=3), (day=2, period=4)] → "週二 第 3 節、週二 第 4 節"
    assert response.context["timeslots_display"] == "週二 第 3 節、週二 第 4 節"


def test_no_aplus_badge_when_no_grade_records(client) -> None:
    """Without any GradeDistributionRecord, the hero must not render
    the "A+ 0%" badge — the domain ``GradeDist()`` default is truthy
    and used to leak a misleading 0% pill onto the page."""
    course, _ = _seed_course_and_student()
    response = client.get(f"/reviews/{course.code}/")
    html = response.content.decode("utf-8")
    assert "badge-aplus" not in html
    assert response.context["latest_grade"] is None


def test_aplus_badge_renders_when_grade_record_has_nonzero_aplus(client) -> None:
    course, _ = _seed_course_and_student()
    GradeDistributionRecord.objects.create(
        course=course,
        year="113-1",
        a_plus_rate=0.42,
        a_rate=0.30,
        b_rate=0.20,
        c_or_lower_rate=0.08,
    )
    response = client.get(f"/reviews/{course.code}/")
    html = response.content.decode("utf-8")
    assert "badge-aplus" in html
    assert "A+ 42%" in html


def test_grade_distribution_empty_state_when_no_records(client) -> None:
    """The "成績分佈" panel must render an empty-state block instead of
    a blank chart when there's no historical grade data."""
    course, _ = _seed_course_and_student()
    response = client.get(f"/reviews/{course.code}/")
    html = response.content.decode("utf-8")
    assert "尚無成績分佈資料" in html
    # The canvas for the chart must not render — only the empty state.
    assert 'id="grade-dist-chart"' not in html


def test_grade_distribution_chart_renders_when_records_exist(client) -> None:
    course, _ = _seed_course_and_student()
    GradeDistributionRecord.objects.create(
        course=course,
        year="113-1",
        a_plus_rate=0.30,
        a_rate=0.40,
        b_rate=0.20,
        c_or_lower_rate=0.10,
    )
    response = client.get(f"/reviews/{course.code}/")
    html = response.content.decode("utf-8")
    assert "尚無成績分佈資料" not in html
    assert 'id="grade-dist-chart"' in html
