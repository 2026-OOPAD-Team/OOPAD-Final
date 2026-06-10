"""NL search LLM-path quality — no dead ends on fuzzy queries.

Tester hit 找不到符合 on 「適合大一新生培養國際視野的有趣課程」 right
after the LLM went live: the parse produced literal keywords (國際視野 /
有趣) and exact-match department strings that matched nothing in the
real catalog. These tests pin the three fixes:

1. ``ParsedQuery.category`` — 通識/共同科 intent filters the real
   category dimension instead of pretending to be a department.
2. NL department tokens resolve against live offering strings
   (資工系 → 資工系（學）), and unresolved tokens degrade to fuzzy
   keywords instead of dead-end hard filters.
3. Zero-result rescue: an over-constrained parse falls back to a fuzzy
   keyword pass over the whole catalog and the page flags the
   relaxation honestly (``nl_relaxed``).

The Anthropic call is stubbed at the view boundary
(``apps.courses.views._anthropic_call``) so no network is involved.
"""
from __future__ import annotations

import json

import pytest
from django.urls import reverse

from apps.core.models import CourseOffering, CourseRecord, TeacherRecord
from domain.search.llm_parser import AnthropicLLMParser

pytestmark = pytest.mark.django_db


def _llm_response(**overrides) -> str:
    base = {
        "days": [],
        "period_range": None,
        "departments": [],
        "department_logic": "or",
        "category": None,
        "grading_sweetness_min": None,
        "credits": None,
        "rating_min": None,
        "a_plus_min": None,
        "no_conflict": False,
        "max_workload": None,
        "keywords": [],
    }
    base.update(overrides)
    return json.dumps(base)


@pytest.fixture(autouse=True)
def _force_llm_provider(monkeypatch):
    """Route every parse through the (stubbed) LLM path."""
    monkeypatch.setenv("DJANGO_NL_PROVIDER", "llm")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.delenv("DJANGO_ENABLE_ML_SEARCH", raising=False)
    yield


@pytest.fixture
def catalog():
    teacher = TeacherRecord.objects.create(
        name="王教授", email="nlq@example.edu", department="CSIE", title="教授",
    )
    ge = CourseRecord.objects.create(
        code="GEC0101", name="國際關係與全球視野", credits=2, teacher=teacher,
        category="ge", timeslots=[{"day": 1, "period": 3}], capacity=80,
    )
    csie = CourseRecord.objects.create(
        code="CSU0001", name="程式設計（一）", credits=3, teacher=teacher,
        category="required", timeslots=[{"day": 2, "period": 3}], capacity=60,
    )
    CourseOffering.objects.create(
        school="ntnu", year=114, term=2, serial_number="0001",
        course_code="GEC0101", name=ge.name, department="通識",
        credits=2, category="ge",
    )
    CourseOffering.objects.create(
        school="ntnu", year=114, term=2, serial_number="0002",
        course_code="CSU0001", name=csie.name, department="資工系（學）",
        credits=3, category="required",
    )
    return {"ge": ge, "csie": csie}


def _search(client, monkeypatch, query: str, llm_json: str):
    monkeypatch.setattr(
        "apps.courses.views._anthropic_call", lambda prompt: llm_json,
    )
    return client.get(reverse("courses:search-nl"), {"q": query})


def test_parser_coerces_category() -> None:
    parser = AnthropicLLMParser(
        anthropic_call=lambda prompt: _llm_response(category="ge"),
    )
    parsed = parser.parse("通識課")
    assert parsed.category == "ge"
    assert not parsed.is_empty()

    junk = AnthropicLLMParser(
        anthropic_call=lambda prompt: _llm_response(category="banana"),
    )
    assert junk.parse("亂講").category is None


def test_fuzzy_ge_query_filters_by_category(client, catalog, monkeypatch):
    """The exact tester query no longer dead-ends: category=ge narrows
    to GE courses and the literal-keyword trap never fires."""
    response = _search(
        client, monkeypatch,
        "適合大一新生培養國際視野的有趣課程",
        _llm_response(category="ge", max_workload=3.5, keywords=["國際"]),
    )
    assert response.status_code == 200
    codes = [c.code for c in response.context["results"]]
    assert codes == ["GEC0101"]
    assert response.context["nl_relaxed"] is False
    # The 類型 chip renders with the Chinese value.
    chips = {
        chip["label"]: chip["value"]
        for chip in response.context["parsed_filters_display"]
    }
    assert chips.get("類型") == "通識"


def test_department_fragment_resolves_to_live_strings(client, catalog, monkeypatch):
    """資工系 (LLM fragment) must match the live 資工系（學） offering."""
    response = _search(
        client, monkeypatch,
        "資工系的課",
        _llm_response(departments=["資工系"]),
    )
    codes = [c.code for c in response.context["results"]]
    assert codes == ["CSU0001"]


def test_zero_results_relax_to_keyword_match(client, catalog, monkeypatch):
    """Over-constrained parse (Sunday-only + keyword) rescues via the
    fuzzy keyword pass and flags the relaxation."""
    response = _search(
        client, monkeypatch,
        "週日的國際課程",
        _llm_response(days=[7], keywords=["國際"]),
    )
    codes = [c.code for c in response.context["results"]]
    assert codes == ["GEC0101"]
    assert response.context["nl_relaxed"] is True
    body = response.content.decode("utf-8")
    assert "已放寬為關鍵字比對" in body


def test_unresolved_department_degrades_to_fuzzy_match(client, catalog, monkeypatch):
    """A hallucinated department narrows by text instead of either
    dead-ending or silently returning the whole catalog."""
    response = _search(
        client, monkeypatch,
        "國際學院的課",
        _llm_response(departments=["國際學院"]),
    )
    codes = [c.code for c in response.context["results"]]
    # 國際 appears in the GE course name via the fuzzy degrade pass
    # (relaxation), not as a department hard filter.
    assert codes == ["GEC0101"]
