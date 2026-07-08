"""F02 synthetic grade/review data must be gated behind an env flag.

The MD5-derived bulk stats and the hand-written curated grade
distributions / reviews are demonstration fiction. They must NOT be
generated on a production deploy: ``DJANGO_SEED_DEMO_STATS`` defaults
to off, so ``seed_data`` produces zero GradeDistributionRecord and zero
canned ReviewRecord rows unless the flag is explicitly set (local demo).
"""
from __future__ import annotations

import io

import pytest
from django.core.management import call_command

from apps.reviews.models import GradeDistributionRecord, ReviewRecord

pytestmark = pytest.mark.django_db


def test_demo_stats_off_by_default(monkeypatch) -> None:
    monkeypatch.delenv("DJANGO_SEED_DEMO_STATS", raising=False)
    call_command("seed_data", stdout=io.StringIO(), stderr=io.StringIO())
    assert GradeDistributionRecord.objects.count() == 0, (
        "synthetic grade rows leaked into a default (production) seed"
    )
    assert ReviewRecord.objects.count() == 0, (
        "canned reviews leaked into a default (production) seed"
    )


def test_demo_stats_generated_when_flag_enabled(monkeypatch) -> None:
    monkeypatch.setenv("DJANGO_SEED_DEMO_STATS", "1")
    call_command("seed_data", stdout=io.StringIO(), stderr=io.StringIO())
    assert GradeDistributionRecord.objects.count() > 0
    assert ReviewRecord.objects.count() > 0


def test_demo_stats_flag_accepts_true_word(monkeypatch) -> None:
    monkeypatch.setenv("DJANGO_SEED_DEMO_STATS", "true")
    call_command("seed_data", stdout=io.StringIO(), stderr=io.StringIO())
    assert GradeDistributionRecord.objects.count() > 0


def test_demo_stats_flag_off_word_stays_disabled(monkeypatch) -> None:
    monkeypatch.setenv("DJANGO_SEED_DEMO_STATS", "false")
    call_command("seed_data", stdout=io.StringIO(), stderr=io.StringIO())
    assert GradeDistributionRecord.objects.count() == 0
    assert ReviewRecord.objects.count() == 0
