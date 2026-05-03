"""Tests for RuleNode Composite (full impl)."""
import pytest

from domain.graduation.rule_node import (
    CreditRule,
    RuleGroup,
    RuleNode,
)


def _credit(code_prefix: str, required: int) -> CreditRule:
    return CreditRule(name=code_prefix, code_prefix=code_prefix, required_credits=required)


def test_credit_rule_passes_when_credits_meet_threshold() -> None:
    r = _credit("CSIE", 60)
    result = r.evaluate(taken_credits={"CSIE": 65})
    assert result.satisfied is True
    assert result.deficit == 0


def test_credit_rule_reports_deficit() -> None:
    r = _credit("CSIE", 60)
    result = r.evaluate(taken_credits={"CSIE": 40})
    assert result.satisfied is False
    assert result.deficit == 20


def test_rule_group_all_passes_when_every_child_passes() -> None:
    g = RuleGroup(name="主修畢業", children=[
        _credit("CSIE", 60),
        _credit("MATH", 12),
    ])
    result = g.evaluate(taken_credits={"CSIE": 60, "MATH": 12})
    assert result.satisfied is True
    assert result.deficit == 0


def test_rule_group_deficit_sums_children() -> None:
    g = RuleGroup(name="主修畢業", children=[
        _credit("CSIE", 60),
        _credit("MATH", 12),
    ])
    result = g.evaluate(taken_credits={"CSIE": 50, "MATH": 8})
    assert result.satisfied is False
    assert result.deficit == 14  # 10 + 4


def test_nested_rule_groups_traverse_recursively() -> None:
    inner = RuleGroup(name="必修", children=[_credit("CSIE", 30)])
    outer = RuleGroup(name="主修", children=[inner, _credit("MATH", 12)])
    result = outer.evaluate(taken_credits={"CSIE": 25, "MATH": 8})
    assert result.satisfied is False
    assert result.deficit == 9  # 5 + 4


def test_rule_node_is_abstract() -> None:
    with pytest.raises(TypeError):
        RuleNode()  # type: ignore[abstract]
