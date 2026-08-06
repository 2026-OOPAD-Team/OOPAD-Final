"""NL search power upgrades — synonym groups, BM25 ranking, LLM rerank.

Three layered improvements over the literal-substring pipeline:

1. Prompt v4 keywords are synonym GROUPS (資安 → [資安, 資訊安全,
   網路安全]); matching is ALL-groups / ANY-synonym so colloquial terms
   reach courses named with their full forms.
2. BM25 (jieba tokens, domain-pure index with injected tokenizer)
   orders the filtered results by relevance instead of catalog order.
3. In 強制模型解析 mode, Claude reranks the top candidates; failures
   (throttle / API / parse) silently keep the BM25 order.
"""
from __future__ import annotations

import json
import logging

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from domain.search.bm25 import BM25Index
from domain.search.llm_parser import AnthropicLLMParser
from domain.search.reranker import LLMReranker, RerankError

pytestmark = pytest.mark.django_db


def _llm_response(**overrides) -> str:
    base = {
        "days": [], "period_range": None, "departments": [],
        "department_logic": "or", "category": None,
        "grading_sweetness_min": None, "credits": None, "rating_min": None,
        "a_plus_min": None, "no_conflict": False, "max_workload": None,
        "instructor": None, "keywords": [],
    }
    base.update(overrides)
    return json.dumps(base)


@pytest.fixture(autouse=True)
def _llm_env(monkeypatch):
    monkeypatch.setenv("DJANGO_NL_PROVIDER", "llm")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.delenv("DJANGO_ENABLE_ML_SEARCH", raising=False)
    yield


@pytest.fixture
def catalog():
    teacher = TeacherRecord.objects.create(
        name="紀人豪", email="sp@example.edu", department="MISC", title="教授",
    )
    StudentRecord.objects.create(
        student_id="sp001", name="搜尋學生", department="CSIE", grade=2,
    )

    def course(code, name, day):
        return CourseRecord.objects.create(
            code=code, name=name, credits=3, teacher=teacher,
            category="elective", timeslots=[{"day": day, "period": 3}],
            capacity=50,
        )

    # Deliberately ordered so code order disagrees with relevance order.
    course("ZSEC02", "資訊安全", 1)
    course("ASEC01", "資訊安全與網路犯罪概論", 2)
    course("NET001", "網路安全實務", 3)
    course("MISC01", "哲學概論", 4)
    return teacher


@pytest.fixture
def signed_in(client):
    """強制模型解析 is a signed-in-only control, so the rerank path needs
    an authenticated client."""
    user = User.objects.create_user(username="sp001", password="testpass123")
    client.force_login(user)
    return user


def _search(client, monkeypatch, query, llm_json, **params):
    monkeypatch.setattr(
        "apps.courses.views._anthropic_call", lambda prompt: llm_json,
    )
    return client.get(
        reverse("courses:search-nl"), {"q": query, **params},
    )


# ---------------------------------------------------------------- 1. groups

def test_parser_coerces_synonym_groups() -> None:
    parser = AnthropicLLMParser(
        anthropic_call=lambda prompt: _llm_response(
            keywords=[["資安", "資訊安全", "網路安全"], ["程式"]],
        ),
    )
    parsed = parser.parse("資安程式課")
    assert parsed.keyword_groups == (
        ("資安", "資訊安全", "網路安全"), ("程式",),
    )
    # Head terms drive chips and fallback display.
    assert parsed.keywords == ("資安", "程式")


def test_parser_accepts_flat_keywords_for_back_compat() -> None:
    parser = AnthropicLLMParser(
        anthropic_call=lambda prompt: _llm_response(keywords=["資安"]),
    )
    parsed = parser.parse("資安課")
    assert parsed.keyword_groups == (("資安",),)
    assert parsed.keywords == ("資安",)


def test_synonym_reaches_full_form_course_names(client, catalog, monkeypatch):
    """資安 (colloquial) matches 資訊安全/網路安全 names via its group."""
    response = _search(
        client, monkeypatch, "資安課程",
        _llm_response(keywords=[["資安", "資訊安全", "網路安全"]]),
    )
    codes = {c.code for c in response.context["results"]}
    assert codes == {"ZSEC02", "ASEC01", "NET001"}


def test_multiple_groups_all_must_hold(client, catalog, monkeypatch):
    response = _search(
        client, monkeypatch, "網路犯罪的資安課",
        _llm_response(keywords=[["資安", "資訊安全"], ["犯罪"]]),
    )
    codes = [c.code for c in response.context["results"]]
    assert codes == ["ASEC01"]


# ---------------------------------------------------------------- 2. BM25

def test_bm25_index_ranks_exact_match_first() -> None:
    index = BM25Index.build(
        documents={
            "A": "machine learning theory",
            "B": "machine shop safety",
            "C": "art history",
        },
        tokenizer=lambda text: text.split(),
    )
    ranked = index.rank(["C", "B", "A"], ["machine", "learning"])
    assert ranked[0] == "A"          # both query tokens
    assert ranked[1] == "B"          # one token
    assert ranked[2] == "C"          # zero tokens, stays last


def test_view_orders_results_by_relevance(client, catalog, monkeypatch):
    """資訊安全 (exact, short name) must outrank the longer titles even
    though its course code sorts last."""
    response = _search(
        client, monkeypatch, "資訊安全的課",
        _llm_response(keywords=[["資訊安全"]]),
    )
    codes = [c.code for c in response.context["results"]]
    assert codes[0] == "ZSEC02"
    assert set(codes) == {"ZSEC02", "ASEC01"}


# ---------------------------------------------------------------- 3. rerank

def test_reranker_parses_order_and_pads_omissions() -> None:
    reranker = LLMReranker(rerank_call=lambda prompt: "[3, 1]")
    order = reranker.rerank("q", ["a", "b", "c"])
    assert order == [2, 0, 1]

    fenced = LLMReranker(rerank_call=lambda prompt: "```json\n[2]\n```")
    assert fenced.rerank("q", ["a", "b"]) == [1, 0]

    junk = LLMReranker(rerank_call=lambda prompt: "not json")
    with pytest.raises(RerankError):
        junk.rerank("q", ["a"])


def test_force_llm_reranks_results(client, catalog, monkeypatch, signed_in):
    monkeypatch.setattr(
        "apps.courses.views._anthropic_rerank_call",
        lambda prompt: "[2, 1]",
    )
    response = _search(
        client, monkeypatch, "資訊安全的課",
        _llm_response(keywords=[["資訊安全"]]),
        force_llm="1",
    )
    assert response.context["nl_reranked"] is True
    codes = [c.code for c in response.context["results"]]
    # BM25 order was [ZSEC02, ASEC01]; the stub swaps them.
    assert codes == ["ASEC01", "ZSEC02"]
    assert "結果已由模型依相關性重新排序" in response.content.decode("utf-8")


def test_rerank_skipped_without_force_llm(client, catalog, monkeypatch, signed_in):
    calls: list[str] = []
    monkeypatch.setattr(
        "apps.courses.views._anthropic_rerank_call",
        lambda prompt: calls.append(prompt) or "[1]",
    )
    response = _search(
        client, monkeypatch, "資訊安全的課",
        _llm_response(keywords=[["資訊安全"]]),
    )
    assert response.context["nl_reranked"] is False
    assert calls == []


def test_rerank_failure_keeps_bm25_order(client, catalog, monkeypatch, signed_in):
    def boom(prompt):
        raise RuntimeError("api down")

    monkeypatch.setattr("apps.courses.views._anthropic_rerank_call", boom)
    response = _search(
        client, monkeypatch, "資訊安全的課",
        _llm_response(keywords=[["資訊安全"]]),
        force_llm="1",
    )
    assert response.context["nl_reranked"] is False
    codes = [c.code for c in response.context["results"]]
    assert codes[0] == "ZSEC02"


def test_rerank_failure_is_logged(client, catalog, monkeypatch, caplog, signed_in):
    # F19: the fallback must stay (nl_reranked False) but the swallowed
    # exception must no longer be silent — it needs a WARNING with the
    # traceback so a broken reranker is diagnosable in prod logs.
    def boom(prompt):
        raise RuntimeError("api down")

    monkeypatch.setattr("apps.courses.views._anthropic_rerank_call", boom)
    with caplog.at_level(logging.WARNING, logger="apps.courses.views"):
        response = _search(
            client, monkeypatch, "資訊安全的課",
            _llm_response(keywords=[["資訊安全"]]),
            force_llm="1",
        )
    assert response.context["nl_reranked"] is False  # fallback preserved
    hits = [r for r in caplog.records if r.levelno >= logging.WARNING
            and "rerank" in r.getMessage().lower()]
    assert hits, "rerank failure should log a WARNING"
    assert hits[0].exc_info is not None  # traceback attached


def test_nl_parse_failure_is_logged(client, catalog, monkeypatch, caplog):
    # F19: a dispatcher parse blow-up used to fall back to an empty
    # ParsedQuery silently; the endpoint must stay alive AND log it.
    class BoomDispatcher:
        llm_parser = None  # read by the view when classifying the parse source

        def parse(self, query):
            raise RuntimeError("parser exploded")

    monkeypatch.setattr(
        "apps.courses.views._build_dispatcher", lambda **kw: BoomDispatcher(),
    )
    with caplog.at_level(logging.WARNING, logger="apps.courses.views"):
        response = client.get(reverse("courses:search-nl"), {"q": "資訊安全"})
    assert response.status_code == 200  # endpoint stays alive
    hits = [r for r in caplog.records if r.levelno >= logging.WARNING
            and "parse" in r.getMessage().lower()]
    assert hits, "NL parse failure should log a WARNING"
