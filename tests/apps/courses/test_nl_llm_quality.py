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


def _seed_surname_catalog():
    """Catalog reproducing the 紀老師的資安課程 tester report: one course
    by a teacher SURNAMED 紀, plus decoys whose names or teachers merely
    contain the character 紀 somewhere."""
    def teacher(name, email):
        return TeacherRecord.objects.create(
            name=name, email=email, department="MISC", title="教授",
        )

    def course(code, name, t, day):
        return CourseRecord.objects.create(
            code=code, name=name, credits=3, teacher=t,
            category="elective", timeslots=[{"day": day, "period": 3}],
            capacity=50,
        )

    course("SEC0001", "資安管理實務", teacher("紀人豪", "chi@example.edu"), 1)
    course("AAM0465", "新物質主義與小說研究", teacher("李紀舍", "lee@example.edu"), 2)
    course("AAM1019", "十九世紀英國自然歷史與文學", teacher("吳雅鳳", "wu@example.edu"), 3)
    course("AAU1300", "捷克文一上", teacher("林學紀", "lin@example.edu"), 4)


def test_surname_plus_topic_narrows_to_the_one_course(client, monkeypatch):
    """紀老師的帥哥資安課程 (tester report): the old parse dumped
    keywords [紀, 資安] through an ANY-token substring match and 94
    rows came back (世紀/十九世紀 names, teachers with 紀 anywhere).
    Prompt v3 routes the surname to instructor (prefix-match for a
    single char) and 資安 stays a topic keyword."""
    _seed_surname_catalog()
    response = _search(
        client, monkeypatch,
        "紀老師的帥哥資安課程",
        _llm_response(instructor="紀", keywords=["資安"]),
    )
    assert [c.code for c in response.context["results"]] == ["SEC0001"]
    assert response.context["nl_relaxed"] is False


def test_multiple_llm_keywords_require_all_tokens(client, monkeypatch):
    """Two LLM keywords mean BOTH must hold — ANY-token matching let a
    single short CJK token flood the page."""
    _seed_surname_catalog()
    teacher = TeacherRecord.objects.get(email="chi@example.edu")
    CourseRecord.objects.create(
        code="SEC0002", name="網路資安實務", credits=3, teacher=teacher,
        category="elective", timeslots=[{"day": 5, "period": 3}], capacity=50,
    )
    response = _search(
        client, monkeypatch,
        "網路資安的課",
        _llm_response(keywords=["網路", "資安"]),
    )
    # SEC0001 (資安管理實務) carries 資安 but not 網路, so the ALL-token
    # pass keeps only 網路資安實務.
    assert [c.code for c in response.context["results"]] == ["SEC0002"]


def test_keyword_miss_keeps_structured_scope(client, monkeypatch):
    """When the teacher filter already narrowed the list but no course
    inside that scope matches the topic keyword literally, keep the
    teacher's courses (flagged relaxed) instead of dumping the user
    into a catalog-wide fuzzy pass that re-floods the page."""
    _seed_surname_catalog()
    teacher = TeacherRecord.objects.get(email="chi@example.edu")
    CourseRecord.objects.create(
        code="SEC0003", name="資訊安全概論", credits=3, teacher=teacher,
        category="elective", timeslots=[{"day": 5, "period": 7}], capacity=50,
    )
    response = _search(
        client, monkeypatch,
        "紀老師的密碼學課程",
        _llm_response(instructor="紀", keywords=["密碼學"]),
    )
    codes = {c.code for c in response.context["results"]}
    # Only 紀人豪's courses — never 李紀舍 / 林學紀 / 世紀-named rows.
    assert codes == {"SEC0001", "SEC0003"}
    assert response.context["nl_relaxed"] is True


def test_parser_coerces_instructor() -> None:
    parser = AnthropicLLMParser(
        anthropic_call=lambda prompt: _llm_response(
            instructor="紀", keywords=["資安"],
        ),
    )
    parsed = parser.parse("紀老師的資安課程")
    assert parsed.instructor == "紀"
    assert parsed.keywords == ("資安",)
    assert not parsed.is_empty()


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
