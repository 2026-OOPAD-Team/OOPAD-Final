"""UC-8 加入規劃 — ProgramsView POST joins a student to a program."""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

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

pytestmark = pytest.mark.django_db

IPHONE_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"


def _program(code: str = "AI-PROG") -> GraduationRequirementRecord:
    return GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
        code=code, name="AI 學程", academic_year=113,
        total_required_credits=9,
    )


def _student_logged_in(client: Client) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="pj001", name="加入學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def test_join_creates_identity_and_redirects_with_banner(client):
    program = _program()
    student = _student_logged_in(client)
    response = client.post(
        reverse("graduation:programs"), {"program_code": program.code},
    )
    assert response.status_code == 302
    assert "joined=" in response["Location"]
    assert StudentIdentityRecord.objects.filter(
        student=student, requirement=program,
    ).exists()


def test_join_is_idempotent(client):
    program = _program()
    student = _student_logged_in(client)
    client.post(reverse("graduation:programs"), {"program_code": program.code})
    client.post(reverse("graduation:programs"), {"program_code": program.code})
    assert StudentIdentityRecord.objects.filter(
        student=student, requirement=program,
    ).count() == 1


def test_join_anonymous_redirects_to_login(client):
    program = _program()
    response = client.post(
        reverse("graduation:programs"), {"program_code": program.code},
    )
    assert response.status_code == 302
    assert "/login/" in response["Location"]
    assert StudentIdentityRecord.objects.count() == 0


def test_join_unknown_program_404(client):
    _student_logged_in(client)
    response = client.post(
        reverse("graduation:programs"), {"program_code": "NOSUCH"},
    )
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Mobile parity — programs_m.html is the ONLY join path for 學程 on a phone
# (IdentityJoinView excludes identity_type=PROGRAM), and dashboard_m.html
# sends the user here, so the mobile card must carry the same POST form the
# desktop template has.
# ---------------------------------------------------------------------------


def _recommendable_program(code: str = "AI-PROG") -> GraduationRequirementRecord:
    """A program missing exactly one course, so it shows up as a recommendation."""
    teacher = TeacherRecord.objects.create(
        name="林教授", email="lin@example.edu", department="CSIE", title="教授",
    )
    courses = [
        CourseRecord.objects.create(
            code=f"{code}-{index}", name=name, credits=3, teacher=teacher,
            category="elective", prereq_codes=[], timeslots=[],
        )
        for index, name in enumerate(("機器學習", "人工智慧"))
    ]
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
        code=code, name="AI 學程", academic_year=113,
        total_required_credits=6,
    )
    rule = RequirementRuleRecord.objects.create(
        requirement=requirement, name="AI 必修", code_prefix=code, min_credits=6,
    )
    for course in courses:
        RequirementCourseRecord.objects.create(
            rule=rule, course=course, is_required=True,
        )
        CourseOfferingRecord.objects.create(course=course, semester="113-1")
    return requirement


def _complete_first_course(student: StudentRecord, code: str) -> None:
    course = CourseRecord.objects.get(code=f"{code}-0")
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=course, semester="112-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        credits_earned=course.credits,
    )


def test_mobile_programs_page_shows_join_form(client):
    program = _recommendable_program()
    student = _student_logged_in(client)
    _complete_first_course(student, program.code)

    response = client.get(reverse("graduation:programs"), HTTP_USER_AGENT=IPHONE_UA)

    content = response.content.decode()
    assert response.status_code == 200
    assert any(t.name == "graduation/programs_m.html" for t in response.templates)
    assert f'action="{reverse("graduation:programs")}"' in content
    assert f'name="program_code" value="{program.code}"' in content
    assert "csrfmiddlewaretoken" in content
    assert "加入規劃" in content


def test_mobile_programs_join_round_trip_shows_joined_state(client):
    program = _recommendable_program()
    student = _student_logged_in(client)
    _complete_first_course(student, program.code)

    join_response = client.post(
        reverse("graduation:programs"),
        {"program_code": program.code},
        HTTP_USER_AGENT=IPHONE_UA,
    )
    assert join_response.status_code == 302
    assert StudentIdentityRecord.objects.filter(
        student=student, requirement=program,
    ).exists()

    response = client.get(join_response["Location"], HTTP_USER_AGENT=IPHONE_UA)

    content = response.content.decode()
    assert response.status_code == 200
    assert any(t.name == "graduation/programs_m.html" for t in response.templates)
    # Success banner driven by ``joined_name`` plus the per-card 已加入 marker.
    assert "已將「AI 學程」加入你的畢業規劃" in content
    assert "已加入" in content
