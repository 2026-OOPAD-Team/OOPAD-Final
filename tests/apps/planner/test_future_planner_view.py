import json

import pytest
from django.urls import reverse

from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)


@pytest.mark.django_db
class TestFuturePlannerView:
    def setup_method(self):
        # 建立測試資料
        self.teacher = TeacherRecord.objects.create(
            name="Test Teacher",
            email="t@test.com",
            department="CSIE",
            title="Professor"
        )
        self.course = CourseRecord.objects.create(
            code="CS101", name="Intro to CS", credits=3, category="required"
        )
        self.student = StudentRecord.objects.create(
            name="Test Student",
            student_id="41247006S",
            department="CSIE",
            grade=2
        )
        self.url = reverse("planner:future")

    def test_view_status_code(self, client):
        """測試頁面是否能正常開啟。"""
        response = client.get(self.url)
        assert response.status_code == 200
        assert "未來預排" in response.content.decode("utf-8")

    def test_recommendation_logic(self, client):
        """測試推薦演算法是否包含建議課程，且排除已修課程。"""
        # 1. 建立一個已修課程
        taken_course = CourseRecord.objects.create(
            code="CS999", name="Already Taken", credits=3, category="required"
        )
        StudentCourseEnrollmentRecord.objects.create(
            student=self.student,
            course=taken_course,
            semester="112-1",
            status=StudentCourseEnrollmentRecord.Status.COMPLETED
        )

        response = client.get(self.url)
        payload = json.loads(response.context["planner_payload"])

        assert "predictions" in payload
        predictions = payload["predictions"]

        codes = [p["code"] for p in predictions]
        assert "CS101" in codes, "CS101 應該出現在建議名單中"
        assert "CS999" not in codes, "已修課程 (CS999) 不應該出現在建議名單中"

    def test_visitor_empty_state(self, client):
        """When no student record resolves, the page renders an empty
        state instead of leaking the first student's plan.

        Previously the view fell back to ``StudentRecord.objects.first()``
        whenever ``resolve_authenticated_student`` returned ``None``. On
        prod this meant anonymous visitors saw the first seeded student's
        semesters while the nav still said 「登入」 — a confusing leak.
        The view now emits ``available: False`` and the template renders
        a "please log in" card.
        """
        # No students in DB → resolve helper returns None.
        StudentRecord.objects.all().delete()
        response = client.get(self.url)
        assert response.status_code == 200

        payload = json.loads(response.context["planner_payload"])
        assert payload["available"] is False
        assert payload["predictions"] == []
        # Empty per-semester buckets still present so the JS can iterate.
        assert all(v == [] for v in payload["current_plan"].values())
        # Login CTA renders on the empty state.
        body = response.content.decode("utf-8")
        assert "請先登入以使用未來預排" in body

    def test_recommendations_carry_reason_string(self, client):
        """Every prediction chip exposes a non-empty ``reason`` so the
        front-end can render the "why" subtitle (Bug 2). The reason
        falls into one of three buckets — graduation-required gap,
        same-department affinity, or generic peer-popularity."""
        response = client.get(self.url)
        payload = json.loads(response.context["planner_payload"])
        predictions = payload["predictions"]
        assert predictions, "expected at least one recommendation row"
        for chip in predictions:
            assert chip.get("reason"), (
                f"recommendation {chip.get('code')} missing reason"
            )
            assert chip["reason"] in {
                "補主修必修缺口", "你的本系課程", "歷年同屆熱門",
            }
