"""BaseReview hierarchy — Template Method Pattern.

  BaseReview (abstract, validate/publish skeleton)
    ├ CourseRating       (concrete — 4-dim numeric ratings)
    ├ StructuredReview   (concrete — 6-field NTU-Rating-style template)
    └ CourseComment      (concrete — free-form short comment)

Owner: TBD (Group E — UC-11, UC-12, UC-13)
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.core.student import Student


@dataclass
class BaseReview(ABC):
    """Template Method: ``publish`` calls ``validate`` then ``_persist``."""

    course: BaseCourse
    author: Student

    def publish(self) -> None:
        """Template Method: validate → persist → notify. Do not override."""
        self.validate()
        self._persist()

    @abstractmethod
    def validate(self) -> None:
        """Raise ValueError if this review is invalid."""

    @abstractmethod
    def _persist(self) -> None:
        """Save this review to the relevant aggregate."""
