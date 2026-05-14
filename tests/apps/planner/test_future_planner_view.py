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

    def test_visitor_fallback(self, client):
        """測試在沒有學生登入的情況下，是否有訪客保底機制。"""
        # 刪除所有學生
        StudentRecord.objects.all().delete()
        response = client.get(self.url)
        assert response.status_code == 200

        # 訪客模式下 payload 應仍可用且顯示訪客相關內容 (或不崩潰)
        payload = json.loads(response.context["planner_payload"])
        assert payload["available"] is True
        # 檢查是否有預設推薦
        assert len(payload["predictions"]) > 0
