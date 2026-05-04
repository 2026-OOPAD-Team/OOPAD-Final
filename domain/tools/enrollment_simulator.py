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

    def simulate(
        self, course_codes: list[str], identity: IdentityProfile | None
    ) -> list[EnrollmentReport]:
        """Estimate lottery admission probability for each requested course.

        For each code the method looks up historical_data[code].  If the code
        is missing or total_applicants is 0, probability=0.0 and sample_size=0.
        Reports are returned in the same order as course_codes.

        Identity differentiation is a future refinement — once the historical
        data is segmented by identity the identity argument will be used to
        filter the relevant sub-population.

        Owner: 黃以謙
        """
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
            else:
                total = entry["total_applicants"]
                got_in = entry["got_in_count"]
                reports.append(
                    EnrollmentReport(
                        course_code=code,
                        probability=got_in / total,
                        sample_size=total,
                    )
                )
        return reports
