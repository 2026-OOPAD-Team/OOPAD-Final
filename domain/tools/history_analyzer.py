"""HistoryAnalyzer — UC-9 four-year planning + UC-8 offering prediction.

Owner: 黃以謙 + 張呈義
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OfferingPrediction:
    """Predicted future offering of a course."""

    course_code: str
    semester: str
    confidence: float  # 0.0 – 1.0


class HistoryAnalyzer:
    """Encapsulates historical course-offering and grade-distribution queries."""

    def predict_offerings(self, course_codes: list[str]) -> list[OfferingPrediction]:
        """Predict which semesters the given courses will be offered.

        Owner: 張呈義
        """
        raise NotImplementedError("UC-9 待 張呈義 實作")
