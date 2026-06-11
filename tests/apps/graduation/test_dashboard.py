import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core.models import StudentRecord
from apps.graduation.models import (
    GraduationRequirementRecord,
    RequirementRuleRecord,
    StudentCreditBucketRecord,
    StudentIdentityRecord,
)

pytestmark = pytest.mark.django_db

IPHONE_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"


def _setup_dashboard_case() -> None:
    student = StudentRecord.objects.create(
        student_id="41143206s",
        name="蔡政翰",
        department="CSIE",
        grade=3,
    )
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
        code="AI",
        name="AI 學程",
        academic_year=113,
        total_required_credits=6,
    )
    RequirementRuleRecord.objects.create(
        requirement=requirement,
        name="AI 必修",
        code_prefix="AI",
        min_credits=6,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)
    StudentCreditBucketRecord.objects.create(student=student, code_prefix="AI", earned_credits=3)


def _minor(code: str = "MATH-MINOR") -> GraduationRequirementRecord:
    return GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MINOR,
        code=code,
        name="數學輔系",
        academic_year=113,
        total_required_credits=20,
    )


def _student_logged_in(client: Client) -> StudentRecord:
    student = StudentRecord.objects.create(
        student_id="md001", name="行動學生", department="CSIE", grade=2,
    )
    user = User.objects.create_user(username=student.student_id, password="x")
    client.force_login(user)
    return student


def test_mobile_dashboard_renders_backend_identity_progress(client) -> None:
    _setup_dashboard_case()

    response = client.get(
        "/graduation/",
        HTTP_USER_AGENT="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)",
    )

    content = response.content.decode()
    assert response.status_code == 200
    assert "AI 學程" in content
    assert "AI 必修" in content
    assert "缺 3 學分" in content


def test_mobile_dashboard_shows_identity_join_form(client) -> None:
    _minor()
    _student_logged_in(client)

    response = client.get(
        reverse("graduation:dashboard"), HTTP_USER_AGENT=IPHONE_UA,
    )

    content = response.content.decode()
    assert response.status_code == 200
    assert any(t.name == "graduation/dashboard_m.html" for t in response.templates)
    assert f'action="{reverse("graduation:identity-join")}"' in content
    assert "設定身分別" in content
    assert "加入身分別" in content
    assert "MATH-MINOR" in content


def test_mobile_dashboard_join_redirect_shows_success_banner(client) -> None:
    minor = _minor()
    _student_logged_in(client)

    join_response = client.post(
        reverse("graduation:identity-join"),
        {"requirement_code": minor.code},
        HTTP_USER_AGENT=IPHONE_UA,
    )
    assert join_response.status_code == 302

    response = client.get(join_response["Location"], HTTP_USER_AGENT=IPHONE_UA)

    content = response.content.decode()
    assert response.status_code == 200
    assert any(t.name == "graduation/dashboard_m.html" for t in response.templates)
    assert "已加入「數學輔系」身分別，下方進度已開始追蹤。" in content


def test_mobile_dashboard_hides_join_form_for_anonymous(client) -> None:
    _minor()
    # A student exists but nobody is logged in: the pytest fallback in
    # resolve_authenticated_student may surface data, yet the join form
    # must stay gated behind request.user.is_authenticated.
    StudentRecord.objects.create(
        student_id="md002", name="未登入學生", department="CSIE", grade=2,
    )

    response = client.get(
        reverse("graduation:dashboard"), HTTP_USER_AGENT=IPHONE_UA,
    )

    content = response.content.decode()
    assert response.status_code == 200
    assert any(t.name == "graduation/dashboard_m.html" for t in response.templates)
    assert f'action="{reverse("graduation:identity-join")}"' not in content
    assert "加入身分別" not in content
