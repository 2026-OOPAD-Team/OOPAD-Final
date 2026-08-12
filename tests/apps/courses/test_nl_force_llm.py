"""NL search 強制模型解析 (?force_llm=1).

In hybrid mode the LLM only fires when the rule parse extracts nothing,
so a rule-parsable query never reaches the model. The 強制使用 Claude
模型解析 checkbox overrides the provider to "llm" for that request —
straight to the model, throttle and rule-fallback-on-failure intact.
A deliberate rules-only deployment is not bypassable from the query
string.
"""
from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from apps.core.models import CourseRecord, TeacherRecord

pytestmark = pytest.mark.django_db

# Rule-parsable query: credits extraction needs no DB resolver, so the
# hybrid path normally never consults the LLM for it.
RULE_PARSABLE_QUERY = "3 學分的課"

LLM_JSON = json.dumps({
    "days": [], "period_range": None, "departments": [],
    "department_logic": "or", "category": None,
    "grading_sweetness_min": None, "credits": 3, "rating_min": None,
    "a_plus_min": None, "no_conflict": False, "max_workload": None,
    "keywords": [],
})


@pytest.fixture
def catalog():
    teacher = TeacherRecord.objects.create(
        name="王教授", email="fl@example.edu", department="CSIE", title="教授",
    )
    return CourseRecord.objects.create(
        code="CSU0001", name="程式設計（一）", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 2, "period": 3}], capacity=60,
    )


@pytest.fixture
def llm_env(monkeypatch):
    monkeypatch.setenv("DJANGO_NL_PROVIDER", "hybrid")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.delenv("DJANGO_ENABLE_ML_SEARCH", raising=False)
    calls: list[str] = []

    def stub(prompt: str) -> str:
        calls.append(prompt)
        return LLM_JSON

    monkeypatch.setattr("apps.courses.views._anthropic_call", stub)
    return calls


@pytest.fixture
def signed_in(client):
    """force_llm is a signed-in-only control (it skips the cost gate)."""
    user = User.objects.create_user(username="s001", password="testpass123")
    client.force_login(user)
    return user


def test_hybrid_skips_model_when_rules_suffice(client, catalog, llm_env, signed_in):
    response = client.get(reverse("courses:search-nl"), {"q": RULE_PARSABLE_QUERY})
    assert response.context["nl_source"] == "rule_high_confidence"
    assert llm_env == []


def test_force_llm_calls_model_even_when_rules_suffice(
    client, catalog, llm_env, signed_in,
):
    response = client.get(
        reverse("courses:search-nl"),
        {"q": RULE_PARSABLE_QUERY, "force_llm": "1"},
    )
    assert response.context["nl_source"] == "llm"
    assert len(llm_env) == 1
    # The model's parse still drives the result list.
    assert [c.code for c in response.context["results"]] == ["CSU0001"]


def test_force_llm_ignored_for_anonymous_visitor(client, catalog, llm_env):
    """The endpoint needs no login, so an anonymous client could otherwise
    burn one model call plus one rerank per request just by appending
    ``&force_llm=1``. The flag is dropped and the page says so."""
    response = client.get(
        reverse("courses:search-nl"),
        {"q": RULE_PARSABLE_QUERY, "force_llm": "1"},
    )
    assert response.context["nl_source"] == "rule_high_confidence"
    assert llm_env == []
    assert response.context["nl_force_llm"] is False
    assert response.context["nl_force_llm_denied"] is True
    assert "強制使用 Claude 模型解析" in response.content.decode("utf-8")


def test_force_llm_checkbox_hidden_from_anonymous_visitor(client, catalog, llm_env):
    body = client.get(
        reverse("courses:search-nl"), {"q": RULE_PARSABLE_QUERY},
    ).content.decode("utf-8")
    assert 'name="force_llm"' not in body


def test_force_llm_ignored_on_rules_only_deployment(
    client, catalog, monkeypatch, signed_in,
):
    monkeypatch.setenv("DJANGO_NL_PROVIDER", "rules")
    monkeypatch.delenv("DJANGO_ENABLE_ML_SEARCH", raising=False)
    calls: list[str] = []
    monkeypatch.setattr(
        "apps.courses.views._anthropic_call",
        lambda prompt: calls.append(prompt) or LLM_JSON,
    )
    response = client.get(
        reverse("courses:search-nl"),
        {"q": RULE_PARSABLE_QUERY, "force_llm": "1"},
    )
    assert response.context["nl_source"] == "rule_only"
    assert calls == []
    # The checkbox is not even offered on rules-only deployments.
    assert 'name="force_llm"' not in response.content.decode("utf-8")


def test_checkbox_renders_and_persists_state(client, catalog, llm_env, signed_in):
    unchecked = client.get(
        reverse("courses:search-nl"), {"q": RULE_PARSABLE_QUERY},
    ).content.decode("utf-8")
    assert 'name="force_llm"' in unchecked
    checked = client.get(
        reverse("courses:search-nl"),
        {"q": RULE_PARSABLE_QUERY, "force_llm": "1"},
    ).content.decode("utf-8")
    assert 'name="force_llm" value="1" checked' in checked
