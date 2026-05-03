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
    """Estimate the probability a student gets each course in stage-1 lottery."""

    def simulate(
        self, course_codes: list[str], identity: IdentityProfile | None
    ) -> list[EnrollmentReport]:
        """Owner: 黃以謙"""
        raise NotImplementedError("UC-14 待 黃以謙 實作")
