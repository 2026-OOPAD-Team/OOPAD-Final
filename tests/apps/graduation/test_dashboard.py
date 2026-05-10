import pytest

from apps.core.models import StudentRecord
from apps.graduation.models import (
    GraduationRequirementRecord,
    RequirementRuleRecord,
    StudentCreditBucketRecord,
    StudentIdentityRecord,
)

pytestmark = pytest.mark.django_db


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
