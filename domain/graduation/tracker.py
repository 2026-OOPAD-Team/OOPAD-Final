"""GraduationTracker ABC + DeficitReport.

Group C entry point. Used by Group B+D+F's TimetablePlanner via
the cross-group contract — see tests/contracts/test_planner_graduation.py.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from domain.graduation.identity_profile import IdentityProfile
from domain.graduation.rule_node import CreditRule, RuleGroup, RuleNode

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.planner.timetable_version import TimetableVersion


@dataclass(frozen=True)
class DeficitReport:
    """Per-identity remaining credits + overall feasibility."""

    per_identity: dict[str, int]  # identity name → credits still needed
    can_graduate: bool


class GraduationTracker(ABC):
    """Aggregate the credit deficit for a student across all their identities."""

    @abstractmethod
    def evaluate(self, version: TimetableVersion) -> DeficitReport:
        """Compute the deficit assuming the student takes ``version``.

        Owner: 蔡政翰
        """


def _gather_rule_prefixes(node: RuleNode) -> set[str]:
    """Walk a rule tree and collect every leaf ``CreditRule.code_prefix``.

    Used by the tracker to figure out which bucket a course code belongs
    to: a course "GETW1101" matches against the longest prefix in this
    set, so it can land in a "GE" bucket even though the literal course
    code starts with "GETW".
    """
    if isinstance(node, CreditRule):
        return {node.code_prefix}
    if isinstance(node, RuleGroup):
        gathered: set[str] = set()
        for child in node.children:
            gathered |= _gather_rule_prefixes(child)
        return gathered
    return set()


def _find_bucket_prefix(code: str, prefixes: set[str]) -> str | None:
    """Longest-prefix match: which bucket does this course code belong to?

    e.g. ``code="GETW1101"`` with ``prefixes={"CSIE", "MATH", "GE"}`` →
    "GE" (4-char "GETW" isn't in the set, 3-char "GET" isn't either,
    2-char "GE" is). ``None`` when no prefix matches.
    """
    for length in range(len(code), 0, -1):
        candidate = code[:length]
        if candidate in prefixes:
            return candidate
    return None


@dataclass(frozen=True)
class SimpleGraduationTracker(GraduationTracker):
    """Reference ``GraduationTracker`` implementation.

    ``taken_credits`` carries the credits a student has already earned
    grouped by code prefix (the bucket keys ``CreditRule`` uses). When
    ``course_lookup`` is supplied the tracker can ALSO score a
    hypothetical ``TimetableVersion``: each course in the version is
    bucketed by longest-prefix-match against the rule tree, its credits
    are accumulated, and the result is summed with ``taken_credits``
    before per-identity deficit evaluation.

    ``course_lookup`` is optional so callers that only care about the
    already-earned snapshot (UC-6 dashboard, UC-7 feasibility) don't
    need to load the whole catalog. UC-3/4/9 callers should pass it so
    "would taking this version graduate me?" gets a real answer.

    ``bucket_overrides`` maps a course code to the bucket prefixes it
    should accrue into, taking precedence over longest-prefix matching.
    Callers build it from real 課程架構 course links so, e.g., a CSU-coded
    elective listed under the 系選修 rule lands in the CSC bucket instead
    of being miscounted as 系必修. The value is a tuple because a course
    designated by several identities accrues into each of their buckets
    (per-identity attribution); an empty / missing entry falls back to
    longest-prefix matching.
    """

    identities: tuple[IdentityProfile, ...]
    taken_credits: dict[str, int]
    course_lookup: dict[str, BaseCourse] = field(default_factory=dict)
    bucket_overrides: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def evaluate(self, version: TimetableVersion) -> DeficitReport:
        combined_credits = self._merge_credits(
            self.taken_credits, self._credits_from_version(version),
        )
        per_identity = {
            identity.name: identity.get_deficit(combined_credits)
            for identity in self.identities
        }
        return DeficitReport(
            per_identity=per_identity,
            can_graduate=all(deficit == 0 for deficit in per_identity.values()),
        )

    def _credits_from_version(self, version: TimetableVersion) -> dict[str, int]:
        """Bucket the version's courses by code prefix → credits earned.

        Returns ``{}`` when no ``course_lookup`` was supplied; callers
        that only have ``course_codes`` strings (no catalog) get the
        old "no contribution from version" behavior, which is still
        better than silently merging zeros.
        """
        if not self.course_lookup:
            return {}

        rule_prefixes = self._rule_prefixes()
        accumulated: dict[str, int] = {}
        for code in version.course_codes:
            course = self.course_lookup.get(code)
            if course is None:
                continue
            buckets = self.bucket_overrides.get(code)
            if not buckets:
                fallback = _find_bucket_prefix(code, rule_prefixes)
                buckets = (fallback,) if fallback is not None else ()
            for bucket in buckets:
                accumulated[bucket] = accumulated.get(bucket, 0) + course.get_credits()
        return accumulated

    def _rule_prefixes(self) -> set[str]:
        """All ``code_prefix`` values mentioned anywhere in the rule trees."""
        prefixes: set[str] = set()
        for identity in self.identities:
            prefixes |= _gather_rule_prefixes(identity.get_rules())
        return prefixes

    @staticmethod
    def _merge_credits(
        taken: dict[str, int], planned: dict[str, int],
    ) -> dict[str, int]:
        """Sum-merge — was previously ``taken | planned`` which OVERWROTE
        the taken count when the same prefix appeared in both. That bug
        meant a student with 30 CSIE credits already earned, planning to
        take 6 more, was treated as having only the 6."""
        merged = dict(taken)
        for prefix, credits in planned.items():
            merged[prefix] = merged.get(prefix, 0) + credits
        return merged
