"""F30 data migration 0006: existing PROGRAM rule prefixes gain the
isolation key in place, while non-program rules are left alone."""
from __future__ import annotations

import importlib

import pytest

from apps.graduation.models import (
    GraduationRequirementRecord,
    RequirementRuleRecord,
)

pytestmark = pytest.mark.django_db

_migration = importlib.import_module(
    "apps.graduation.migrations.0006_isolate_program_bucket_keys"
)


def _program(code: str) -> GraduationRequirementRecord:
    return GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
        code=code, name=code, academic_year=113, total_required_credits=9,
    )


def test_migration_isolates_existing_program_prefix_and_leaves_major():
    from django.apps import apps as django_apps

    program = _program("AI-PROG-113")
    RequirementRuleRecord.objects.create(
        requirement=program, name="核心", code_prefix="CSC", min_credits=9,
    )
    major = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.MAJOR,
        code="SU47-U1-115", name="資工系", academic_year=115,
        total_required_credits=128,
    )
    RequirementRuleRecord.objects.create(
        requirement=major, name="系選修", code_prefix="CSC", min_credits=54,
    )

    _migration.isolate_program_bucket_keys(django_apps, None)

    program_rule = RequirementRuleRecord.objects.get(requirement=program)
    major_rule = RequirementRuleRecord.objects.get(requirement=major)
    # Program prefix now carries the #<code> isolation key; the identically
    # prefixed major 系選修 rule is untouched (only PROGRAM rows convert).
    assert program_rule.code_prefix == "CSC#AI-PROG-113"
    assert major_rule.code_prefix == "CSC"


def test_migration_is_idempotent():
    from django.apps import apps as django_apps

    program = _program("DE-PROG-113")
    RequirementRuleRecord.objects.create(
        requirement=program, name="核心", code_prefix="CSC#DE-PROG-113",
        min_credits=9,
    )

    _migration.isolate_program_bucket_keys(django_apps, None)

    rule = RequirementRuleRecord.objects.get(requirement=program)
    # Already isolated — a second pass must not double-append the key.
    assert rule.code_prefix == "CSC#DE-PROG-113"
