"""RuleNode — Composite Pattern for graduation requirement trees.

  RuleNode (abstract)
    ├ RuleGroup    (composite — children are RuleNodes)
    └ CreditRule   (leaf — required credits per code-prefix bucket)

This is the canonical Composite Pattern example for the project. Group C
(蔡政翰) writes IdentityProfile subclasses that build trees out of these.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(frozen=True)
class RuleResult:
    """Outcome of evaluating a RuleNode against a student's taken credits."""

    name: str
    satisfied: bool
    deficit: int  # credits still needed (0 if satisfied)


class RuleNode(ABC):
    """Tree node — either a RuleGroup (internal) or CreditRule (leaf)."""

    name: str

    @abstractmethod
    def evaluate(self, taken_credits: dict[str, int]) -> RuleResult:
        """Compute satisfied/deficit for this node.

        Args:
            taken_credits: Mapping from code-prefix bucket → credits earned.
                e.g. ``{"CSIE": 65, "MATH": 12, "GE": 24}``.
        """


@dataclass(frozen=True)
class CreditRule(RuleNode):
    """Leaf rule: require >= ``required_credits`` from a single bucket."""

    name: str
    code_prefix: str
    required_credits: int

    def evaluate(self, taken_credits: dict[str, int]) -> RuleResult:
        earned = taken_credits.get(self.code_prefix, 0)
        deficit = max(0, self.required_credits - earned)
        return RuleResult(
            name=self.name,
            satisfied=deficit == 0,
            deficit=deficit,
        )


@dataclass(frozen=True)
class RuleGroup(RuleNode):
    """Composite rule: AND of all children. Deficit is the sum of child deficits."""

    name: str
    children: list[RuleNode] = field(default_factory=list)

    def evaluate(self, taken_credits: dict[str, int]) -> RuleResult:
        results = [child.evaluate(taken_credits) for child in self.children]
        total_deficit = sum(r.deficit for r in results)
        return RuleResult(
            name=self.name,
            satisfied=total_deficit == 0,
            deficit=total_deficit,
        )
