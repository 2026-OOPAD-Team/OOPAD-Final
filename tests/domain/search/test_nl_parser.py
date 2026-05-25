"""Unit tests for the rule-based NL parser, LLM parser, and dispatcher.

These tests cover the domain-layer parsing logic only — they do not
touch Django ORM, do not make network calls, and do not require an
``ANTHROPIC_API_KEY``. The LLM call is replaced by a stub callable.
"""
from __future__ import annotations

import pytest

from domain.search.llm_parser import AnthropicLLMParser, LLMParseError
from domain.search.mlservice import NLQueryDispatcher
from domain.search.nl_parser import ParsedQuery, RuleBasedNLParser


@pytest.fixture
def parser() -> RuleBasedNLParser:
    """Parser with a static dept resolver — predictable for assertions.

    The lambda mimics what the live ``CourseOffering`` lookup returns:
    "資工" / "資工系" map to ``["CSIE"]``, "生科" / "生科系" map to
    ``["生科系"]``, everything else returns empty.
    """
    def resolver(alias: str) -> list[str]:
        if "資工" in alias:
            return ["CSIE"]
        if "生科" in alias:
            return ["生科系"]
        if "數學" in alias:
            return ["MATH"]
        if "通識" in alias:
            return ["通識"]
        return []
    return RuleBasedNLParser(dept_resolver=resolver)


# ---------------------------------------------------------------------------
# Rule-based parser
# ---------------------------------------------------------------------------


def test_extract_days_friday(parser: RuleBasedNLParser) -> None:
    """禮拜五 should map to day=5."""
    result = parser.parse("禮拜五的課")
    assert result.days == (5,)


def test_extract_days_multiple(parser: RuleBasedNLParser) -> None:
    """週一跟週三 → days=(1, 3)."""
    result = parser.parse("週一跟週三的課")
    assert set(result.days) == {1, 3}


def test_extract_period_range_morning(parser: RuleBasedNLParser) -> None:
    """早上 should map to period_range=(1, 4)."""
    result = parser.parse("我想找早上的課")
    assert result.period_range == (1, 4)


def test_extract_period_range_afternoon(parser: RuleBasedNLParser) -> None:
    """下午 should map to period_range=(5, 9)."""
    result = parser.parse("下午的選修")
    assert result.period_range == (5, 9)


def test_extract_grading_sweetness(parser: RuleBasedNLParser) -> None:
    """甜一點 → grading_sweetness_min=3.0."""
    result = parser.parse("甜一點的課")
    assert result.grading_sweetness_min == 3.0


def test_extract_grading_sweetness_strict(parser: RuleBasedNLParser) -> None:
    """甜 (no modifier) → 4.0; stricter than 甜一點."""
    result = parser.parse("找一門很甜的課")
    assert result.grading_sweetness_min == 4.0


def test_extract_two_departments_or(parser: RuleBasedNLParser) -> None:
    """資工系或生科系 → departments=("CSIE", "生科系"), logic="or"."""
    result = parser.parse("資工系或生科系")
    assert set(result.departments) == {"CSIE", "生科系"}
    assert result.department_logic == "or"


def test_extract_full_compound_query(parser: RuleBasedNLParser) -> None:
    """The motivating example — all four structured fields populated."""
    result = parser.parse("禮拜五早上甜一點資工系或生科系")
    assert result.days == (5,)
    assert result.period_range == (1, 4)
    assert result.grading_sweetness_min == 3.0
    assert set(result.departments) == {"CSIE", "生科系"}
    assert result.department_logic == "or"


def test_extract_credits(parser: RuleBasedNLParser) -> None:
    """3 學分 → credits=3."""
    result = parser.parse("我要 3 學分的通識")
    assert result.credits == 3


def test_extract_no_conflict(parser: RuleBasedNLParser) -> None:
    """不衝堂 → no_conflict=True."""
    result = parser.parse("不衝堂的課")
    assert result.no_conflict is True


# ---------------------------------------------------------------------------
# New predicates wired in to close the "週三沒課的線代" prod bug.
# ---------------------------------------------------------------------------


def test_extract_free_day_negation(parser: RuleBasedNLParser) -> None:
    """週三沒課 means student wants Wednesday free, NOT classes on Wed."""
    result = parser.parse("週三沒課的線代")
    assert result.free_days == (3,)
    assert result.days == ()


def test_extract_free_day_via_bu_yao(parser: RuleBasedNLParser) -> None:
    """不要週X / 避開週X also map to free_days, not days."""
    result = parser.parse("不要週三的課")
    assert result.free_days == (3,)
    assert result.days == ()
    result = parser.parse("避開週五")
    assert result.free_days == (5,)


def test_extract_positive_day_not_flipped(parser: RuleBasedNLParser) -> None:
    """A bare 週X without a negation still produces a positive day."""
    result = parser.parse("週三的課")
    assert result.days == (3,)
    assert result.free_days == ()


def test_extract_period_start_chinese_ordinal(
    parser: RuleBasedNLParser,
) -> None:
    """第一節 → period_start=1; 第三節 → 3."""
    result = parser.parse("週一第一節")
    assert result.period_start == 1
    result = parser.parse("第三節的課")
    assert result.period_start == 3


def test_extract_period_start_arabic_digit(parser: RuleBasedNLParser) -> None:
    """第3節 (Arabic digit form) also picks up."""
    result = parser.parse("第3節的課")
    assert result.period_start == 3


def test_extract_period_start_letter(parser: RuleBasedNLParser) -> None:
    """NTNU evening periods A..E (11..15) — letters parse to 11..15."""
    result = parser.parse("第A節的課")
    assert result.period_start == 11


def test_extract_rating_min(parser: RuleBasedNLParser) -> None:
    """評價4以上 / 評分4以上 → rating_min=4.0."""
    result = parser.parse("評價4以上的課")
    assert result.rating_min == 4.0
    result = parser.parse("評分高於 3.5")
    assert result.rating_min == 3.5


def test_extract_rating_min_ignores_credits_number(
    parser: RuleBasedNLParser,
) -> None:
    """3 學分 must NOT be mistaken for a rating."""
    result = parser.parse("3 學分的通識")
    assert result.rating_min is None
    assert result.credits == 3


def test_extract_instructor_lao_shi(parser: RuleBasedNLParser) -> None:
    """X 老師 picks up the name."""
    result = parser.parse("林軒田老師的課")
    assert result.instructor == "林軒田"


def test_extract_instructor_jiao_shou(parser: RuleBasedNLParser) -> None:
    """X 教授 also picks up."""
    result = parser.parse("陳教授的線代")
    assert result.instructor == "陳教授" or result.instructor == "陳"
    # Subject alias should still resolve in the same query.
    assert "線性代數" in result.subject_keywords


def test_extract_subject_alias_xian_dai(parser: RuleBasedNLParser) -> None:
    """線代 → subject_keywords containing 線性代數."""
    result = parser.parse("線代")
    assert "線性代數" in result.subject_keywords


def test_extract_subject_alias_does_not_double_count(
    parser: RuleBasedNLParser,
) -> None:
    """微積分 (full form) maps to itself, not twice."""
    result = parser.parse("微積分")
    assert result.subject_keywords == ("微積分",)


def test_combined_query_full_predicates(parser: RuleBasedNLParser) -> None:
    """週一第一節3學分且評價4以上的課 — every structured field set."""
    result = parser.parse("週一第一節3學分且評價4以上的課")
    assert result.days == (1,)
    assert result.period_start == 1
    assert result.credits == 3
    assert result.rating_min == 4.0


def test_combined_query_free_day_plus_subject(
    parser: RuleBasedNLParser,
) -> None:
    """週三沒課的線代 — free_days + subject_keywords, no positive day."""
    result = parser.parse("週三沒課的線代")
    assert result.free_days == (3,)
    assert result.days == ()
    assert "線性代數" in result.subject_keywords


def test_is_empty_with_new_fields() -> None:
    """``is_empty`` must consider new fields too."""
    assert ParsedQuery(free_days=(3,)).is_empty() is False
    assert ParsedQuery(period_start=1).is_empty() is False
    assert ParsedQuery(instructor="林軒田").is_empty() is False
    assert ParsedQuery(subject_keywords=("線性代數",)).is_empty() is False


def test_unmatched_terms_become_keywords(parser: RuleBasedNLParser) -> None:
    """Words not in any rule table land in ``keywords``."""
    result = parser.parse("機器學習")
    assert "機器學習" in result.keywords or any(
        "機器" in k or "學習" in k for k in result.keywords
    )


def test_empty_query_returns_empty(parser: RuleBasedNLParser) -> None:
    """Empty / whitespace query returns an empty ParsedQuery."""
    result = parser.parse("")
    assert result == ParsedQuery()
    assert result.is_empty()


def test_parsed_query_is_empty_helper() -> None:
    """``is_empty`` returns True only when no structured field is set."""
    assert ParsedQuery().is_empty() is True
    assert ParsedQuery(keywords=("x",)).is_empty() is True  # keywords don't count
    assert ParsedQuery(days=(1,)).is_empty() is False
    assert ParsedQuery(period_range=(1, 4)).is_empty() is False
    assert ParsedQuery(no_conflict=True).is_empty() is False


# ---------------------------------------------------------------------------
# LLM parser
# ---------------------------------------------------------------------------


def test_llm_parser_decodes_clean_json() -> None:
    """Happy path — well-formed JSON response."""
    response = (
        '{"days":[5],"period_range":[1,4],"departments":["CSIE","生科系"],'
        '"department_logic":"or","grading_sweetness_min":3.0,"credits":null,'
        '"rating_min":null,"a_plus_min":null,"no_conflict":false,'
        '"max_workload":null,"keywords":[]}'
    )
    parser = AnthropicLLMParser(anthropic_call=lambda _: response)
    result = parser.parse("禮拜五早上甜一點資工系或生科系")
    assert result.days == (5,)
    assert result.period_range == (1, 4)
    assert set(result.departments) == {"CSIE", "生科系"}
    assert result.grading_sweetness_min == 3.0


def test_llm_parser_strips_markdown_fence() -> None:
    """LLM sometimes wraps output in ```json ... ```; we strip it."""
    fenced = "```json\n{\"days\": [1], \"period_range\": null}\n```"
    parser = AnthropicLLMParser(anthropic_call=lambda _: fenced)
    result = parser.parse("週一")
    assert result.days == (1,)


def test_llm_parser_rejects_invalid_json() -> None:
    """Malformed JSON raises LLMParseError so dispatcher can fall back."""
    parser = AnthropicLLMParser(anthropic_call=lambda _: "not json at all")
    with pytest.raises(LLMParseError):
        parser.parse("anything")


def test_llm_parser_drops_out_of_range_days() -> None:
    """Day integers outside 1..7 are silently dropped."""
    response = '{"days":[5, 99, 0, 3]}'
    parser = AnthropicLLMParser(anthropic_call=lambda _: response)
    result = parser.parse("週一")
    assert result.days == (5, 3)


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------


def test_dispatcher_rules_provider_uses_rule_parser(
    parser: RuleBasedNLParser,
) -> None:
    """provider="rules" never touches the LLM parser, even if provided."""
    def boom(_query: str) -> str:
        raise AssertionError("LLM should not be called in rules provider")
    llm = AnthropicLLMParser(anthropic_call=boom)
    dispatcher = NLQueryDispatcher(
        provider="rules",
        rule_parser=parser,
        llm_parser=llm,
    )
    result = dispatcher.parse("禮拜五早上")
    assert result.days == (5,)
    assert result.period_range == (1, 4)


def test_dispatcher_hybrid_uses_rule_when_high_confidence(
    parser: RuleBasedNLParser,
) -> None:
    """When the rule pass extracts a structured filter, no LLM call."""
    def boom(_query: str) -> str:
        raise AssertionError("LLM should not be called when rules confident")
    llm = AnthropicLLMParser(anthropic_call=boom)
    dispatcher = NLQueryDispatcher(
        provider="hybrid",
        rule_parser=parser,
        llm_parser=llm,
    )
    result = dispatcher.parse("週三早上資工系")
    assert result.days == (3,)
    assert result.period_range == (1, 4)
    assert set(result.departments) == {"CSIE"}


def test_llm_parser_fallback_on_rule_empty(
    parser: RuleBasedNLParser,
) -> None:
    """When rule extracts nothing structured, dispatcher calls LLM.

    The rule path now picks up instructor names too, so we pick a
    bare topic keyword the rules can't classify ("人工智慧導論") to
    force the fallback.
    """
    response = '{"days":[2],"period_range":null,"departments":[],"keywords":["人工智慧"]}'
    llm = AnthropicLLMParser(anthropic_call=lambda _: response)
    dispatcher = NLQueryDispatcher(
        provider="hybrid",
        rule_parser=parser,
        llm_parser=llm,
    )
    result = dispatcher.parse("人工智慧導論")
    # LLM filled in days=[2] via the canned response.
    assert result.days == (2,)


def test_llm_parser_failure_falls_back_to_rule(
    parser: RuleBasedNLParser,
) -> None:
    """When the LLM raises, dispatcher returns the rule-based result."""
    def boom(_query: str) -> str:
        raise RuntimeError("simulated 5xx from Anthropic")
    llm = AnthropicLLMParser(anthropic_call=boom)
    dispatcher = NLQueryDispatcher(
        provider="hybrid",
        rule_parser=parser,
        llm_parser=llm,
    )
    # Query with no structured signal — rule returns empty, LLM raises,
    # dispatcher must still return the (empty) rule result, not raise.
    result = dispatcher.parse("林軒田老師的課")
    assert isinstance(result, ParsedQuery)


def test_dispatcher_llm_only_falls_back_to_rule_on_failure(
    parser: RuleBasedNLParser,
) -> None:
    """provider="llm" still falls back to rule on API error — fail-open."""
    def boom(_query: str) -> str:
        raise RuntimeError("api down")
    llm = AnthropicLLMParser(anthropic_call=boom)
    dispatcher = NLQueryDispatcher(
        provider="llm",
        rule_parser=parser,
        llm_parser=llm,
    )
    result = dispatcher.parse("週四下午")
    # Should be the rule-based result, not an exception.
    assert result.days == (4,)
    assert result.period_range == (5, 9)


def test_dispatcher_hybrid_without_llm_parser_returns_rule(
    parser: RuleBasedNLParser,
) -> None:
    """Missing llm_parser silently degrades to rule-based path."""
    dispatcher = NLQueryDispatcher(
        provider="hybrid",
        rule_parser=parser,
        llm_parser=None,
    )
    result = dispatcher.parse("林軒田老師的課")
    # Rule extracts no structured filter; no LLM available; the
    # dispatcher must still return the rule's keyword-bearing result.
    assert isinstance(result, ParsedQuery)


def test_dispatcher_none_provider_returns_rule(
    parser: RuleBasedNLParser,
) -> None:
    """provider="none" is the legacy jieba-only safety net."""
    dispatcher = NLQueryDispatcher(provider="none", rule_parser=parser)
    result = dispatcher.parse("禮拜三")
    assert result.days == (3,)
