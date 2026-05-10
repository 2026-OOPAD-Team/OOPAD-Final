"""UC-4 並排比較 — VersionSummary + VersionComparison.

Pure domain layer. Given a TimetableVersion, computes summary stats
(total credits, empty-slot count, conflict pairs, per-identity deficit).
A VersionComparison wraps multiple summaries and exposes set-level diffs.

Owner: 黃以謙 + 張呈義 (Group B+D+F)

Cross-group dependencies (TYPE_CHECKING only — type-level coupling, no
runtime imports between sibling domain groups):
- domain.planner.timetable_version.TimetableVersion (same group)
- domain.graduation.tracker.GraduationTracker (cross-group — allowed via
  .importlinter ignore_imports for documented contract dependencies)
- domain.core.course.BaseCourse (core, always allowed)
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.graduation.tracker import GraduationTracker
    from domain.planner.timetable_version import TimetableVersion


# 5 weekdays * 15 periods = 75 slots in a standard NTNU week.
_TOTAL_WEEK_SLOTS = 5 * 15


@dataclass(frozen=True)
class VersionSummary:
    """Aggregate statistics for a single TimetableVersion.

    Args:
        version_id: From TimetableVersion.version_id.
        course_codes: From TimetableVersion.course_codes (denormalized for
            convenience; matches version.course_codes).
        total_credits: Sum of credits across all courses in version.
        empty_slot_count: Number of (day, period) slots NOT occupied by any
            course. Out of ``_TOTAL_WEEK_SLOTS`` (75).
        conflict_pairs: Tuple of ``(code_a, code_b)`` pairs where the two
            courses time-conflict. Should be empty for any version produced
            by ``TimetablePlanner.generate_combinations`` (which filters
            conflicts), but reported here for sanity.
        per_identity_deficit: From ``GraduationTracker.evaluate(version)``.
            Maps identity name -> credits still short.
        can_graduate: From the same DeficitReport.
    """

    version_id: str
    course_codes: tuple[str, ...]
    total_credits: int
    empty_slot_count: int
    conflict_pairs: tuple[tuple[str, str], ...]
    per_identity_deficit: dict[str, int]
    can_graduate: bool


@dataclass(frozen=True)
class VersionComparison:
    """Side-by-side wrapper for 2 or more VersionSummary objects."""

    summaries: tuple[VersionSummary, ...]

    @property
    def common_courses(self) -> frozenset[str]:
        """Course codes present in EVERY version of the comparison.

        Empty if there are no summaries.
        """
        if not self.summaries:
            return frozenset()
        return frozenset.intersection(
            *(frozenset(s.course_codes) for s in self.summaries)
        )

    @property
    def unique_courses_by_version(self) -> dict[str, frozenset[str]]:
        """Courses present in only ONE version (per version_id).

        Returns empty dict if no summaries.
        """
        if not self.summaries:
            return {}
        sets_per_version = {
            s.version_id: frozenset(s.course_codes) for s in self.summaries
        }
        result: dict[str, frozenset[str]] = {}
        for vid, courses in sets_per_version.items():
            other = frozenset().union(
                *(c for other_vid, c in sets_per_version.items() if other_vid != vid)
            )
            result[vid] = courses - other
        return result

    @property
    def best_for_graduation(self) -> str | None:
        """version_id with smallest total deficit (sum across identities).

        Returns None if comparison has no summaries. Ties broken by version_id
        sort order (deterministic).
        """
        if not self.summaries:
            return None
        return min(
            self.summaries,
            key=lambda s: (sum(s.per_identity_deficit.values()), s.version_id),
        ).version_id

    @property
    def credit_range(self) -> tuple[int, int]:
        """(min, max) total_credits across versions. (0, 0) if empty."""
        if not self.summaries:
            return (0, 0)
        credits = [s.total_credits for s in self.summaries]
        return (min(credits), max(credits))


def build_version_summary(
    version: TimetableVersion,
    course_lookup: dict[str, BaseCourse],
    tracker: GraduationTracker,
) -> VersionSummary:
    """Compute the VersionSummary for ``version``.

    Args:
        version: The TimetableVersion to summarize.
        course_lookup: Maps course_code -> BaseCourse domain object. MUST
            contain entries for every code in ``version.course_codes``.
        tracker: GraduationTracker used to compute per-identity deficit.

    Raises:
        KeyError: if ``version.course_codes`` references a code not in
            ``course_lookup`` (fail-loud per project convention — better
            than silently dropping unknown courses).
    """
    courses: list[BaseCourse] = []
    for code in version.course_codes:
        if code not in course_lookup:
            raise KeyError(
                f"course code {code!r} in version "
                f"{version.version_id!r} is not in course_lookup"
            )
        courses.append(course_lookup[code])

    total_credits = sum(c.get_credits() for c in courses)

    occupied: set[tuple[int, int]] = set()
    for course in courses:
        for slot in course.timeslots:
            occupied.add((slot.day, slot.period))
    empty_slot_count = _TOTAL_WEEK_SLOTS - len(occupied)

    conflict_pairs: list[tuple[str, str]] = []
    for a, b in itertools.combinations(courses, 2):
        if a.conflicts(b):
            conflict_pairs.append((a.code, b.code))

    deficit_report = tracker.evaluate(version)

    return VersionSummary(
        version_id=version.version_id,
        course_codes=version.course_codes,
        total_credits=total_credits,
        empty_slot_count=empty_slot_count,
        conflict_pairs=tuple(conflict_pairs),
        per_identity_deficit=deficit_report.per_identity,
        can_graduate=deficit_report.can_graduate,
    )


def compare_versions(
    versions: list[TimetableVersion],
    course_lookup: dict[str, BaseCourse],
    tracker: GraduationTracker,
) -> VersionComparison:
    """Compare multiple TimetableVersions side-by-side.

    Spec says UI shows 2-3 versions; this function accepts any number
    (caller enforces UI cap). Returns an empty VersionComparison if
    versions is empty.
    """
    summaries = tuple(
        build_version_summary(v, course_lookup, tracker)
        for v in versions
    )
    return VersionComparison(summaries=summaries)
