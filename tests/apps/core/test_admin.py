"""Django Admin registration tests.

The 系統管理員 (administrator) actor operates through Django Admin; an
empty admin site means that actor is non-functional. These tests pin
that the spec-relevant models are registered and that a superuser can
load the admin index + the moderation / rule-maintenance changelists.
"""
import pytest
from django.contrib import admin
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from apps.graduation.models import GraduationRequirementRecord
from apps.reviews.models import GradeDistributionRecord, ReviewRecord

pytestmark = pytest.mark.django_db


def test_spec_models_are_registered() -> None:
    """The models behind the three spec admin tasks (catalog
    maintenance, grad-rule maintenance, review moderation) must be
    registered, or the administrator actor has nothing to operate."""
    for model in (
        TeacherRecord,
        CourseRecord,
        StudentRecord,
        ReviewRecord,             # 心得審核
        GradeDistributionRecord,  # 歷史成績匯入
        GraduationRequirementRecord,  # 規則維護
    ):
        assert model in admin.site._registry, f"{model.__name__} not registered in admin"


def _superuser() -> User:
    return User.objects.create_superuser(
        username="admin", email="admin@ntnu.edu.tw", password="demo1234",
    )


def test_admin_index_loads_for_superuser() -> None:
    _superuser()
    client = Client()
    assert client.login(username="admin", password="demo1234")
    response = client.get(reverse("admin:index"))
    assert response.status_code == 200


def test_review_moderation_changelist_loads() -> None:
    _superuser()
    client = Client()
    client.login(username="admin", password="demo1234")
    response = client.get(reverse("admin:reviews_reviewrecord_changelist"))
    assert response.status_code == 200


def test_grad_requirement_changelist_loads() -> None:
    _superuser()
    client = Client()
    client.login(username="admin", password="demo1234")
    response = client.get(
        reverse("admin:graduation_graduationrequirementrecord_changelist"),
    )
    assert response.status_code == 200
