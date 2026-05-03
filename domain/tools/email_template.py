"""EmailTemplateGenerator — UC-15 add-class petition email.

Owner: 張呈義
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse


class EmailTemplateGenerator:
    """Produce ``mailto:`` URLs for add-class petitions."""

    def generate(self, course: BaseCourse | None) -> str:
        """Return a mailto URL with subject + body filled in.

        Owner: 張呈義
        """
        raise NotImplementedError("UC-15 待 張呈義 實作")
