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
        # Suggestions now come from identity-required gaps + the
        # student's own department, so the fixture course must carry a
        # same-department teacher to qualify.
        self.course = CourseRecord.objects.create(
            code="CS101", name="Intro to CS", credits=3,
            category="required", teacher=self.teacher,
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
        front-end can render the "why" subtitle. The reason falls into
        one of three buckets — identity-required gap, same-department
        required, or same-department elective."""
        response = client.get(self.url)
        payload = json.loads(response.context["planner_payload"])
        predictions = payload["predictions"]
        assert predictions, "expected at least one recommendation row"
        for chip in predictions:
            assert chip.get("reason"), (
                f"recommendation {chip.get('code')} missing reason"
            )
            assert chip["reason"] in {
                "補畢業必修缺額", "課程架構選修", "本系必修", "本系選修",
            }

    def test_unrelated_departments_are_not_recommended(self, client):
        """Tester feedback: the old pipeline topped suggestions up with
        order_by("?") random catalog rows, so a CSIE student saw 華語 /
        體育 noise. Other-department courses must stay out now."""
        other_teacher = TeacherRecord.objects.create(
            name="Other", email="o@test.com",
            department="MATH", title="Professor",
        )
        CourseRecord.objects.create(
            code="MATH1001", name="微積分", credits=3,
            category="required", teacher=other_teacher,
        )
        response = client.get(self.url)
        payload = json.loads(response.context["planner_payload"])
        codes = [p["code"] for p in payload["predictions"]]
        assert "MATH1001" not in codes
        assert "CS101" in codes

    def test_identity_required_gap_ranks_first(self, client):
        """A required course from a JOINED identity's rules outranks
        plain same-department picks and carries the gap reason."""
        from apps.graduation.models import (
            GraduationRequirementRecord,
            RequirementCourseRecord,
            RequirementRuleRecord,
            StudentIdentityRecord,
        )
        gap_course = CourseRecord.objects.create(
            code="CSIE9999", name="畢業必修", credits=3,
            category="required", teacher=self.teacher,
        )
        requirement = GraduationRequirementRecord.objects.create(
            identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
            code="CSIE-MAJOR", name="資工主修", academic_year=113,
            total_required_credits=3,
        )
        rule = RequirementRuleRecord.objects.create(
            requirement=requirement, name="系必修",
            code_prefix="CSIE", min_credits=3,
        )
        RequirementCourseRecord.objects.create(
            rule=rule, course=gap_course, is_required=True,
        )
        StudentIdentityRecord.objects.create(
            student=self.student, requirement=requirement,
        )
        response = client.get(self.url)
        payload = json.loads(response.context["planner_payload"])
        predictions = payload["predictions"]
        assert predictions[0]["code"] == "CSIE9999"
        assert predictions[0]["reason"] == "補畢業必修缺額"
        assert predictions[0]["is_required"] is True

    def _seed_identity_with_required(self, count: int) -> list[str]:
        """Create one joined identity whose rules require ``count`` courses."""
        from apps.graduation.models import (
            GraduationRequirementRecord,
            RequirementCourseRecord,
            RequirementRuleRecord,
            StudentIdentityRecord,
        )
        requirement = GraduationRequirementRecord.objects.create(
            identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
            code="CSIE-MAJOR-T", name="資工主修", academic_year=113,
            total_required_credits=128,
        )
        rule = RequirementRuleRecord.objects.create(
            requirement=requirement, name="系必修",
            code_prefix="GAP", min_credits=30,
        )
        codes = []
        for i in range(1, count + 1):
            course = CourseRecord.objects.create(
                code=f"GAP{i:04d}", name=f"必修缺額{i}", credits=3,
                category="required", teacher=self.teacher,
            )
            RequirementCourseRecord.objects.create(
                rule=rule, course=course, is_required=True,
            )
            codes.append(course.code)
        StudentIdentityRecord.objects.create(
            student=self.student, requirement=requirement,
        )
        return codes

    def test_saved_plan_does_not_starve_the_tray(self, client):
        """Tester report: placing all 8 chips and saving left the tray
        empty forever. The pool must exclude saved-draft codes BEFORE
        the 8-chip cap so the tray refills with fresh candidates."""
        from apps.planner.models import FuturePlanRecord
        codes = self._seed_identity_with_required(10)
        # grade=2 → editable columns are 4..7; park 8 chips in one.
        FuturePlanRecord.objects.create(
            student=self.student, plan={"4": codes[:8]},
        )
        response = client.get(self.url)
        payload = json.loads(response.context["planner_payload"])
        predicted = [p["code"] for p in payload["predictions"]]
        assert codes[8] in predicted and codes[9] in predicted
        assert not set(codes[:8]) & set(predicted)

    def test_elective_links_backfill_with_their_own_reason(self, client):
        """課程架構-linked electives fill the tray after required gaps
        and carry the 課程架構選修 reason chip subtitle."""
        from apps.graduation.models import (
            RequirementCourseRecord,
            RequirementRuleRecord,
            StudentIdentityRecord,
        )
        self._seed_identity_with_required(2)
        identity = StudentIdentityRecord.objects.get(student=self.student)
        elective_rule = RequirementRuleRecord.objects.create(
            requirement=identity.requirement, name="系選修",
            code_prefix="ELEC", min_credits=10,
        )
        elective = CourseRecord.objects.create(
            code="ELEC0001", name="架構選修", credits=3,
            category="elective", teacher=self.teacher,
        )
        RequirementCourseRecord.objects.create(
            rule=elective_rule, course=elective, is_required=False,
        )
        response = client.get(self.url)
        payload = json.loads(response.context["planner_payload"])
        by_code = {p["code"]: p for p in payload["predictions"]}
        assert "ELEC0001" in by_code
        assert by_code["ELEC0001"]["reason"] == "課程架構選修"

    def test_payload_carries_search_url(self, client):
        response = client.get(self.url)
        payload = json.loads(response.context["planner_payload"])
        assert payload["search_url"] == reverse("planner:future-search")

    def test_payload_carries_candidate_batch_add_url(self, client):
        """F26-2: the per-semester "加入候選池" action posts to the shared
        batch-add endpoint, so the URL must ride along in the payload the
        same way ``save_url``/``search_url`` already do."""
        response = client.get(self.url)
        payload = json.loads(response.context["planner_payload"])
        assert payload["candidate_batch_add_url"] == reverse(
            "planner:candidate-batch-add",
        )

    def test_visitor_payload_also_carries_candidate_batch_add_url(self, client):
        """Same key must exist on the anonymous empty-state payload too,
        for shape parity with save_url/search_url (JS never uses it on
        this branch since bootstrap short-circuits on available=False)."""
        StudentRecord.objects.all().delete()
        response = client.get(self.url)
        payload = json.loads(response.context["planner_payload"])
        assert payload["candidate_batch_add_url"] == reverse(
            "planner:candidate-batch-add",
        )
