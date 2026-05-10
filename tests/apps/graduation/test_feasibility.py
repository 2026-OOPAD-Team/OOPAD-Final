import pytest

from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.graduation.models import (
    CourseOfferingRecord,
    GraduationRequirementRecord,
    RequirementCourseRecord,
    RequirementRuleRecord,
    StudentCreditBucketRecord,
    StudentIdentityRecord,
)
from apps.graduation.views import FeasibilityView

pytestmark = pytest.mark.django_db


def _setup_feasibility_case() -> None:
    teacher = TeacherRecord.objects.create(
        name="林教授",
        email="feasibility@example.edu",
        department="CSIE",
        title="教授",
    )
    completed = CourseRecord.objects.create(
        code="CSIE4010",
        name="機器學習",
        credits=3,
        teacher=teacher,
        category="elective",
        prereq_codes=[],
        timeslots=[],
    )
    missing = CourseRecord.objects.create(
        code="CSIE4070",
        name="人工智慧",
        credits=3,
        teacher=teacher,
        category="elective",
        prereq_codes=[],
        timeslots=[],
    )
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
        code="AI",
        name="AI 學程",
        academic_year=113,
        total_required_credits=6,
    )
    rule = RequirementRuleRecord.objects.create(
        requirement=requirement,
        name="AI 必修",
        code_prefix="AI",
        min_credits=6,
    )
    RequirementCourseRecord.objects.create(rule=rule, course=completed, is_required=True)
    RequirementCourseRecord.objects.create(rule=rule, course=missing, is_required=True)
    CourseOfferingRecord.objects.create(course=missing, semester="113-1")
    student = StudentRecord.objects.create(
        student_id="41143206s",
        name="蔡政翰",
        department="CSIE",
        grade=3,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)
    StudentCreditBucketRecord.objects.create(student=student, code_prefix="AI", earned_credits=3)
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=completed,
        semester="112-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        credits_earned=completed.credits,
    )


def test_feasibility_view_exposes_backend_context(rf) -> None:
    _setup_feasibility_case()
    request = rf.get("/graduation/feasibility/?target=113-1")
    request.is_mobile = False
    view = FeasibilityView()
    view.setup(request)

    context = view.get_context_data()

    assert context["target_semester"] == "113-1"
    assert context["feasibility_summary"]["feasible"] is False
    assert context["feasibility_summary"]["blocker_count"] == 2
    assert context["risks"][0].course_code == "CSIE4070"
    assert context["credit_deficits"] == [{"identity_name": "AI 學程", "deficit": 3}]


def test_feasibility_page_renders_backend_data(client) -> None:
    _setup_feasibility_case()

    response = client.get("/graduation/feasibility/?target=113-1")

    content = response.content.decode()
    assert response.status_code == 200
    assert "113-1 畢業不可行" in content
    assert "人工智慧" in content
    assert "尚未排入目標畢業前的修課計畫" in content


def test_mobile_feasibility_page_renders_backend_data(client) -> None:
    _setup_feasibility_case()

    response = client.get(
        "/graduation/feasibility/?target=113-1",
        HTTP_USER_AGENT="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)",
    )

    content = response.content.decode()
    assert response.status_code == 200
    assert "畢業時程模擬" in content
    assert "人工智慧" in content
    assert "尚缺 3 學分" in content
