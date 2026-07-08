"""B2 third-party (LLM) disclosure on the natural-language search page.

The NL search sends the raw query text to Anthropic Claude when the
deployment's provider actually calls the model. The page must disclose
this honestly: shown when the LLM path is live, hidden on a rules-only
deployment where no query ever leaves the server.
"""
from __future__ import annotations

import pytest
from django.urls import reverse

from apps.core.models import CourseRecord, TeacherRecord

pytestmark = pytest.mark.django_db


@pytest.fixture
def catalog():
    teacher = TeacherRecord.objects.create(
        name="王教授", email="disc@example.edu", department="CSIE", title="教授",
    )
    return CourseRecord.objects.create(
        code="CSU0900", name="程式設計（一）", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 2, "period": 3}], capacity=60,
    )


def test_disclosure_shown_when_llm_provider_enabled(client, catalog, monkeypatch):
    monkeypatch.setenv("DJANGO_NL_PROVIDER", "hybrid")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.delenv("DJANGO_ENABLE_ML_SEARCH", raising=False)
    response = client.get(reverse("courses:search-nl"))
    html = response.content.decode("utf-8")
    assert response.context["nl_llm_active"] is True
    assert "Anthropic" in html
    assert "第三方" in html


def test_disclosure_absent_when_rules_only(client, catalog, monkeypatch):
    monkeypatch.setenv("DJANGO_NL_PROVIDER", "rules")
    monkeypatch.delenv("DJANGO_ENABLE_ML_SEARCH", raising=False)
    response = client.get(reverse("courses:search-nl"))
    html = response.content.decode("utf-8")
    assert response.context["nl_llm_active"] is False
    assert "Anthropic" not in html


def test_disclosure_absent_when_key_missing_even_in_hybrid(client, catalog, monkeypatch):
    # hybrid provider but no API key → the LLM never fires, so the
    # "sent to Anthropic" claim would be dishonest.
    monkeypatch.setenv("DJANGO_NL_PROVIDER", "hybrid")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("DJANGO_ENABLE_ML_SEARCH", raising=False)
    response = client.get(reverse("courses:search-nl"))
    html = response.content.decode("utf-8")
    assert response.context["nl_llm_active"] is False
    assert "Anthropic" not in html
