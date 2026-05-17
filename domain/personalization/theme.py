"""UC-17 — Timetable theme store, via Strategy pattern.

Each concrete ``TimetableTheme`` exposes a set of CSS-variable
overrides that the base template applies to the ``<html>`` element.
``ThemeStore`` is a tiny catalog the view consults.

The strategies live in the domain layer so the choice of "which theme
to render with" is pure logic. The view layer reads the user's pick
from ``request.session`` and ``apps.personalization.services`` plugs
the matching theme's CSS variables into the template context.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


class TimetableTheme(ABC):
    """A swappable visual theme for the timetable view.

    Subclasses set ``name`` (machine id) and ``display_name`` (user-
    facing label) and implement ``css_variables`` to override any of
    the CSS custom properties defined in ``static/css/tokens.css``.
    """

    name: str = "abstract"
    display_name: str = ""
    description: str = ""

    @abstractmethod
    def css_variables(self) -> dict[str, str]:
        """Return CSS variable overrides for this theme.

        Keys must include the leading ``--`` (e.g. ``"--primary-700"``).
        Values are CSS expressions (color hex, ``hsl(...)``, etc.).
        """


@dataclass(frozen=True)
class LightTheme(TimetableTheme):
    """Default light theme — close to the original tokens."""

    name: str = "light"
    display_name: str = "晝光"
    description: str = "預設亮色，米白底配深藍重點。"

    def css_variables(self) -> dict[str, str]:
        # Empty overrides == falls back to the default tokens.css values.
        return {}


@dataclass(frozen=True)
class DarkTheme(TimetableTheme):
    """Dark mode — easier on the eyes for late-night planning."""

    name: str = "dark"
    display_name: str = "暗夜"
    description: str = "深底淺字，適合熬夜排課。"

    def css_variables(self) -> dict[str, str]:
        return {
            "--bg":             "#0f172a",
            "--bg-elevated":    "#1e293b",
            "--bg-subtle":      "#334155",
            "--bg-hover":       "#475569",
            "--text":           "#f8fafc",
            "--text-muted":     "#cbd5e1",
            "--text-soft":      "#94a3b8",
            "--border":         "#334155",
            "--border-strong":  "#475569",
            "--primary-500":    "#6096d2",
            "--primary-700":    "#93c5fd",
            "--primary-50":     "rgba(96,150,210,0.18)",
            "--primary-100":    "rgba(96,150,210,0.24)",
            "--accent-500":     "#f59e0b",
            "--accent-700":     "#fbbf24",
        }


@dataclass(frozen=True)
class ClassicTheme(TimetableTheme):
    """High-contrast 紙本課表 look — bordered, low-saturation, monospace."""

    name: str = "classic"
    display_name: str = "經典紙本"
    description: str = "高對比黑白，向紙本課表致敬。"

    def css_variables(self) -> dict[str, str]:
        return {
            "--bg":             "#fdfaf3",
            "--bg-elevated":    "#ffffff",
            "--bg-subtle":      "#f4ede0",
            "--bg-hover":       "#e8dec6",
            "--text":           "#1f2937",
            "--text-muted":     "#374151",
            "--text-soft":      "#6b7280",
            "--border":         "#1f2937",
            "--border-strong":  "#111827",
            "--primary-500":    "#1f2937",
            "--primary-700":    "#0f172a",
            "--primary-50":     "#e5e7eb",
            "--primary-100":    "#d1d5db",
            "--accent-500":     "#92400e",
            "--accent-700":     "#78350f",
        }


@dataclass(frozen=True)
class ThemeStore:
    """Catalog of available themes.

    ``themes`` order = display order in the theme-picker UI. The first
    entry is treated as the default when a user has no preference set.
    """

    themes: list[TimetableTheme] = field(default_factory=list)

    def names(self) -> list[str]:
        return [t.name for t in self.themes]

    def find(self, name: str) -> TimetableTheme | None:
        """Return the theme matching ``name``, else None."""
        for theme in self.themes:
            if theme.name == name:
                return theme
        return None

    def default(self) -> TimetableTheme:
        """Return the default theme (raises if empty)."""
        if not self.themes:
            raise ValueError("ThemeStore is empty — register at least one theme.")
        return self.themes[0]


def default_store() -> ThemeStore:
    """Construct the standard 3-theme store used by ``apps.personalization``.

    Kept here so the catalog stays in the domain layer where the
    Strategy classes live — app code shouldn't have to know the
    concrete class list.
    """
    return ThemeStore(themes=[LightTheme(), DarkTheme(), ClassicTheme()])
