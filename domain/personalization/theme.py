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
class SakuraTheme(TimetableTheme):
    """Soft pink + cream — spring-semester vibes."""

    name: str = "sakura"
    display_name: str = "櫻花季"
    description: str = "粉嫩淡櫻配米白，適合三月開學那一週。"

    def css_variables(self) -> dict[str, str]:
        return {
            "--bg":             "#fff5f7",
            "--bg-elevated":    "#ffffff",
            "--bg-subtle":      "#fce4ec",
            "--bg-hover":       "#f8bbd0",
            "--text":           "#4a148c",
            "--text-muted":     "#6a1b9a",
            "--text-soft":      "#8e24aa",
            "--border":         "#f8bbd0",
            "--border-strong":  "#ec407a",
            "--primary-500":    "#ec407a",
            "--primary-700":    "#c2185b",
            "--primary-50":     "#fce4ec",
            "--primary-100":    "#f8bbd0",
            "--accent-500":     "#ff8a65",
            "--accent-700":     "#f4511e",
        }


@dataclass(frozen=True)
class ForestTheme(TimetableTheme):
    """Earthy greens + warm browns — calm long study sessions."""

    name: str = "forest"
    display_name: str = "林間"
    description: str = "森林綠搭木紋棕，視覺低刺激不疲勞。"

    def css_variables(self) -> dict[str, str]:
        return {
            "--bg":             "#f1f8e9",
            "--bg-elevated":    "#ffffff",
            "--bg-subtle":      "#dcedc8",
            "--bg-hover":       "#c5e1a5",
            "--text":           "#1b5e20",
            "--text-muted":     "#2e7d32",
            "--text-soft":      "#388e3c",
            "--border":         "#aed581",
            "--border-strong":  "#689f38",
            "--primary-500":    "#689f38",
            "--primary-700":    "#33691e",
            "--primary-50":     "#f1f8e9",
            "--primary-100":    "#dcedc8",
            "--accent-500":     "#a1887f",
            "--accent-700":     "#6d4c41",
        }


@dataclass(frozen=True)
class OceanTheme(TimetableTheme):
    """Cool blue + cyan — for those midnight library sessions."""

    name: str = "ocean"
    display_name: str = "海洋"
    description: str = "湛藍與青綠，像在海邊讀書一樣涼快。"

    def css_variables(self) -> dict[str, str]:
        return {
            "--bg":             "#e0f7fa",
            "--bg-elevated":    "#ffffff",
            "--bg-subtle":      "#b2ebf2",
            "--bg-hover":       "#80deea",
            "--text":           "#006064",
            "--text-muted":     "#00838f",
            "--text-soft":      "#0097a7",
            "--border":         "#80deea",
            "--border-strong":  "#00acc1",
            "--primary-500":    "#0097a7",
            "--primary-700":    "#006064",
            "--primary-50":     "#e0f7fa",
            "--primary-100":    "#b2ebf2",
            "--accent-500":     "#26a69a",
            "--accent-700":     "#00796b",
        }


@dataclass(frozen=True)
class TwilightTheme(TimetableTheme):
    """Dark purple + indigo — evening-coding mood."""

    name: str = "twilight"
    display_name: str = "暮光"
    description: str = "深紫加靛藍，夜間長時間排課不刺眼。"

    def css_variables(self) -> dict[str, str]:
        return {
            "--bg":             "#1a1a2e",
            "--bg-elevated":    "#16213e",
            "--bg-subtle":      "#0f3460",
            "--bg-hover":       "#1e3a5f",
            "--text":           "#e9d5ff",
            "--text-muted":     "#c4b5fd",
            "--text-soft":      "#a78bfa",
            "--border":         "#4c1d95",
            "--border-strong":  "#6d28d9",
            "--primary-500":    "#a78bfa",
            "--primary-700":    "#c4b5fd",
            "--primary-50":     "rgba(167,139,250,0.18)",
            "--primary-100":    "rgba(167,139,250,0.24)",
            "--accent-500":     "#f59e0b",
            "--accent-700":     "#fbbf24",
        }


@dataclass(frozen=True)
class SolarizedDarkTheme(TimetableTheme):
    """Ethan Schoonover's Solarized Dark palette — developer classic."""

    name: str = "solarized-dark"
    display_name: str = "Solarized Dark"
    description: str = "工程師最愛的低疲勞暗色配色，base16 經典。"

    def css_variables(self) -> dict[str, str]:
        return {
            "--bg":             "#002b36",   # base03
            "--bg-elevated":    "#073642",   # base02
            "--bg-subtle":      "#586e75",   # base01
            "--bg-hover":       "#657b83",   # base00
            "--text":           "#fdf6e3",   # base3
            "--text-muted":     "#eee8d5",   # base2
            "--text-soft":      "#93a1a1",   # base1
            "--border":         "#073642",
            "--border-strong":  "#586e75",
            "--primary-500":    "#268bd2",   # blue
            "--primary-700":    "#2aa198",   # cyan
            "--primary-50":     "rgba(38,139,210,0.18)",
            "--primary-100":    "rgba(38,139,210,0.24)",
            "--accent-500":     "#b58900",   # yellow
            "--accent-700":     "#cb4b16",   # orange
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
    """Construct the standard theme catalog used by ``apps.personalization``.

    Kept here so the catalog stays in the domain layer where the
    Strategy classes live — app code shouldn't have to know the
    concrete class list. Order matters: index 0 is the default for
    new sessions, and the picker UI renders themes in this order.
    """
    return ThemeStore(themes=[
        LightTheme(),
        DarkTheme(),
        ClassicTheme(),
        SakuraTheme(),
        ForestTheme(),
        OceanTheme(),
        TwilightTheme(),
        SolarizedDarkTheme(),
    ])
