"""Skeleton tests for IdentityProfile ABC."""

from domain.graduation.identity_profile import Major
from domain.graduation.rule_node import CreditRule, RuleGroup


def test_major_reports_credit_deficit() -> None:
    rules = RuleGroup(name="資工主修", children=[
        CreditRule(name="資工必修", code_prefix="CSIE", required_credits=60),
        CreditRule(name="通識", code_prefix="GE", required_credits=28),
    ])
    major = Major(name="主修 · 資工系", rules=rules)

    result = major.check_credits({"CSIE": 50, "GE": 20})

    assert result.satisfied is False
    assert result.deficit == 18
