"""IdentityProfile ABC — multi-identity credit tracking (UC-6).

  IdentityProfile (abstract)
    ├ Major          (concrete, by 蔡政翰)
    ├ DoubleMajor    (concrete, by 蔡政翰)
    ├ Minor          (concrete, by 蔡政翰)
    └ Program        (concrete, by 蔡政翰)

Owner: 蔡政翰 (Group C)
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.graduation.rule_node import RuleNode, RuleResult


class IdentityProfile(ABC):
    """A student identity (主修/雙主修/輔修/學程) with its own rule tree."""

    @abstractmethod
    def get_rules(self) -> RuleNode:
        """Return the root RuleNode for this identity."""

    @abstractmethod
    def check_credits(self, taken_credits: dict[str, int]) -> RuleResult:
        """Evaluate the rules against the given credit map."""

    @abstractmethod
    def get_deficit(self, taken_credits: dict[str, int]) -> int:
        """Total credits still needed for this identity to graduate."""


@dataclass(frozen=True)
class BaseIdentityProfile(IdentityProfile):
    name: str
    rules: RuleNode
    def get_rules(self) -> RuleNode:
        return self.rules
    def check_credits(self, taken_credits: dict[str, int]) -> RuleResult:
        return self.rules.evaluate(taken_credits)
    def get_deficit(self, taken_credits: dict[str, int]) -> int:
        return self.check_credits(taken_credits).deficit

@dataclass(frozen=True)
# Major 主修
class Major(BaseIdentityProfile):
    pass

@dataclass(frozen=True)
# DoubleMajor 雙主修
class DoubleMajor(BaseIdentityProfile):
    pass

@dataclass(frozen=True)
# Minor 輔修
class Minor(BaseIdentityProfile):
    pass

@dataclass(frozen=True)
# Program 學程
class Program(BaseIdentityProfile):
    pass
