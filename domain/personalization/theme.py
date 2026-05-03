"""TimetableTheme + ThemeStore — UC-17 theme store.

Strategy Pattern. Owner: TBD (Group G)
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


class TimetableTheme(ABC):
    """A swappable visual theme for the timetable view."""

    name: str

    @abstractmethod
    def css_variables(self) -> dict[str, str]:
        """Return CSS variable overrides for this theme."""


@dataclass
class ThemeStore:
    """Catalog of available themes. Owner: TBD"""

    themes: list[TimetableTheme]
