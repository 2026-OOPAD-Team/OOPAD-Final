"""UC-17 timetable theme tests."""
from __future__ import annotations

import pytest

from domain.personalization.theme import (
    ClassicTheme,
    DarkTheme,
    LightTheme,
    ThemeStore,
    TimetableTheme,
    default_store,
)


class TestConcreteThemes:
    def test_light_theme_has_empty_override(self) -> None:
        """LightTheme deliberately overrides nothing — it IS the default."""
        assert LightTheme().css_variables() == {}

    def test_dark_theme_overrides_bg_to_dark(self) -> None:
        vars_ = DarkTheme().css_variables()
        # spot-check one key — the rest are the same pattern.
        assert vars_["--bg"] == "#0f172a"
        # All override keys must use the CSS custom-property prefix.
        assert all(k.startswith("--") for k in vars_)

    def test_classic_theme_overrides_a_high_contrast_palette(self) -> None:
        vars_ = ClassicTheme().css_variables()
        assert vars_["--primary-700"] == "#0f172a"
        assert all(k.startswith("--") for k in vars_)

    def test_themes_are_concrete_subclasses(self) -> None:
        for cls in (LightTheme, DarkTheme, ClassicTheme):
            assert issubclass(cls, TimetableTheme)
            assert isinstance(cls(), TimetableTheme)

    def test_themes_expose_display_metadata(self) -> None:
        for theme in (LightTheme(), DarkTheme(), ClassicTheme()):
            assert theme.name != "abstract"
            assert theme.display_name        # non-empty Traditional Chinese
            assert theme.description


class TestThemeStore:
    def test_default_store_has_three_themes_light_first(self) -> None:
        store = default_store()
        assert [t.name for t in store.themes] == ["light", "dark", "classic"]
        assert isinstance(store.default(), LightTheme)

    def test_find_returns_match_or_none(self) -> None:
        store = default_store()
        assert store.find("dark").name == "dark"
        assert store.find("nonexistent") is None

    def test_empty_store_raises_on_default(self) -> None:
        with pytest.raises(ValueError, match="empty"):
            ThemeStore().default()
