import pytest
from django.test import RequestFactory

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
    StudentIdentityRecord,
)
from apps.graduation.services import recommend_programs_for_student
from apps.graduation.views import ProgramsView

pytestmark = pytest.mark.django_db


def _teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授",
        email="lin@example.edu",
        department="CSIE",
        title="教授",
    )


def _course(
    teacher: TeacherRecord,
    code: str,
    name: str,
    credits: int = 3,
) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code,
        name=name,
        credits=credits,
        teacher=teacher,
        category="elective",
        prereq_codes=[],
        timeslots=[],
    )


def _program_with_courses(
    *,
    code: str,
    name: str,
    courses: tuple[CourseRecord, ...],
) -> GraduationRequirementRecord:
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
        code=code,
        name=name,
        academic_year=113,
        total_required_credits=sum(course.credits for course in courses),
    )
    rule = RequirementRuleRecord.objects.create(
        requirement=requirement,
        name=f"{name} 必修",
        code_prefix=code,
        min_credits=requirement.total_required_credits,
    )
    for course in courses:
        RequirementCourseRecord.objects.create(rule=rule, course=course, is_required=True)
        CourseOfferingRecord.objects.create(course=course, semester="113-1")
    return requirement


def test_recommend_programs_for_student_uses_completed_and_planned_courses() -> None:
    teacher = _teacher()
    completed = _course(teacher, "CSIE4010", "機器學習")
    planned = _course(teacher, "CSIE4020", "深度學習")
    missing = _course(teacher, "MATH3010", "機率論")
    program = _program_with_courses(
        code="AI",
        name="AI 學程",
        courses=(completed, planned, missing),
    )
    student = StudentRecord.objects.create(
        student_id="41143206s",
        name="蔡政翰",
        department="CSIE",
        grade=3,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=program)
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=completed,
        semester="112-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        credits_earned=completed.credits,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=planned,
        semester="113-1",
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )

    recommendations = recommend_programs_for_student(student)

    assert len(recommendations) == 1
    recommendation = recommendations[0]
    assert recommendation.name == "AI 學程"
    assert recommendation.is_joined is True
    assert [course.code for course in recommendation.missing_courses] == ["MATH3010"]


def test_programs_view_exposes_recommendation_context() -> None:
    teacher = _teacher()
    completed = _course(teacher, "CSIE4010", "機器學習")
    missing = _course(teacher, "CSIE4070", "人工智慧")
    program = _program_with_courses(
        code="AI",
        name="AI 學程",
        courses=(completed, missing),
    )
    student = StudentRecord.objects.create(
        student_id="41143206s",
        name="蔡政翰",
        department="CSIE",
        grade=3,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=program)
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=completed,
        semester="112-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        credits_earned=completed.credits,
    )

    request = RequestFactory().get("/graduation/programs/")
    request.is_mobile = False
    view = ProgramsView()
    view.setup(request)
    context = view.get_context_data()

    assert context["recommendation_count"] == 1
    assert context["student_summary"]["department"] == "CSIE"
    assert context["program_recommendations"][0]["name"] == "AI 學程"
    assert (
        context["program_recommendations"][0]["missing_courses"][0]["code"]
        == "CSIE4070"
    )


def test_programs_page_renders_backend_recommendations(client) -> None:
    teacher = _teacher()
    completed = _course(teacher, "CSIE4010", "機器學習")
    missing = _course(teacher, "CSIE4070", "人工智慧")
    program = _program_with_courses(
        code="AI",
        name="AI 學程",
        courses=(completed, missing),
    )
    student = StudentRecord.objects.create(
        student_id="41143206s",
        name="蔡政翰",
        department="CSIE",
        grade=3,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=program)
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=completed,
        semester="112-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        credits_earned=completed.credits,
    )

    response = client.get("/graduation/programs/")

    assert response.status_code == 200
    assert "AI 學程" in response.content.decode()
    assert "人工智慧" in response.content.decode()
