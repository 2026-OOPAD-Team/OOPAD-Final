"""Teacher — course owner. Used by BaseCourse, evaluated by reviews."""
from __future__ import annotations

import re
from dataclasses import dataclass

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True)
class Teacher:
    """Faculty member who owns one or more courses.

    Args:
        name: Display name (Chinese).
        email: Contact email.
        department: Department code (e.g. "CSIE").
        title: Position title (e.g. "教授" / "副教授" / "助理教授" / "兼任").
    """

    name: str
    email: str
    department: str
    title: str

    def __post_init__(self) -> None:
        if not _EMAIL_RE.match(self.email):
            raise ValueError(f"invalid email: {self.email!r}")

    @property
    def full_label(self) -> str:
        """Display string e.g. '林軒田 教授'."""
        return f"{self.name} {self.title}"
