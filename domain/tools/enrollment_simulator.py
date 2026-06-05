"""EnrollmentSimulator — UC-14 first-stage enrollment lottery simulation.

Owner: 黃以謙 + 張呈義
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.graduation.identity_profile import IdentityProfile


@dataclass(frozen=True)
class EnrollmentReport:
    """Predicted enrollment chance for a single course."""

    course_code: str
    probability: float  # 0.0 – 1.0
    sample_size: int


class EnrollmentSimulator:
    """Estimate the probability a student gets each course in stage-1 lottery.

    Args:
        historical_data: Optional mapping of course_code -> dict with
            ``total_applicants`` and ``got_in_count`` keys.  When None
            (default), all courses receive probability=0.0 and sample_size=0.
    """

    def __init__(
        self,
        historical_data: dict[str, dict[str, int]] | None = None,
    ) -> None:
        self._historical_data = historical_data

    # How strongly an identity-priority course's admission chance is
    # pulled toward certainty. NTNU runs identity-priority students in an
    # earlier enrollment round, so a course required by the student's
    # identity is materially easier to get. Modelled as closing half the
    # remaining gap to 1.0: p' = p + (1 - p) * BOOST.
    _PRIORITY_BOOST = 0.5

    def simulate(
        self,
        course_codes: list[str],
        identity: IdentityProfile | None = None,
        *,
        priority_codes: frozenset[str] | None = None,
    ) -> list[EnrollmentReport]:
        """Estimate lottery admission probability for each requested course.

        For each code the method looks up historical_data[code]. If the code
        is missing or total_applicants is 0, the base probability is 0.0 and
        sample_size=0. Reports are returned in the same order as course_codes.

        身分優先序 (identity priority): ``priority_codes`` is the set of
        course codes that the student's identity (major / double-major /
        minor / program) requires. NTNU enrols identity-priority students
        in an earlier round, so the base probability for those courses is
        boosted toward 1.0 (see ``_PRIORITY_BOOST``). A course with no
        historical data still gets 0.0 even when prioritised — priority
        can't manufacture a sample.

        ``identity`` is accepted for API symmetry / future per-identity
        historical segmentation; the active priority signal is the
        resolved ``priority_codes`` set computed by the view layer.

        Owner: 黃以謙
        """
        priority = priority_codes or frozenset()
        reports: list[EnrollmentReport] = []
        for code in course_codes:
            entry = self._historical_data.get(code) if self._historical_data else None
            if entry is None or entry.get("total_applicants", 0) == 0:
                reports.append(
                    EnrollmentReport(
                        course_code=code,
                        probability=0.0,
                        sample_size=0,
                    )
                )
                continue
            total = entry["total_applicants"]
            got_in = entry["got_in_count"]
            base = got_in / total
            if code in priority:
                base = base + (1.0 - base) * self._PRIORITY_BOOST
            reports.append(
                EnrollmentReport(
                    course_code=code,
                    probability=base,
                    sample_size=total,
                )
            )
        return reports
