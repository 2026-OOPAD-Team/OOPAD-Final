"""CalendarSyncAdapter ABC — UC-16 Google Calendar sync.

Adapter Pattern. Owner: TBD (Group G)
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.planner.timetable_version import TimetableVersion


class CalendarSyncAdapter(ABC):
    """Adapt a calendar service to the planner's TimetableVersion."""

    @abstractmethod
    def sync(self, version: TimetableVersion) -> None:
        """Push or update the given version to the underlying calendar."""
