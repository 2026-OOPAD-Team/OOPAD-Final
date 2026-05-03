"""TimetableVersion — one saved version of a student's timetable.

Owner: 黃以謙 + 張呈義 (Group B+D+F)
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TimetableVersion:
    """An immutable snapshot of a student's chosen courses.

    Args:
        version_id: Stable opaque ID (e.g. "v1", "spring-conservative").
        course_codes: Tuple of course codes in this version.
    """

    version_id: str
    course_codes: tuple[str, ...]
