"""UC-17 timetable theme tests."""
from __future__ import annotations

import pytest

from domain.personalization.theme import (
    ClassicTheme,
    DarkTheme,
    ForestTheme,
    LightTheme,
    OceanTheme,
    SakuraTheme,
    SolarizedDarkTheme,
    ThemeStore,
    TimetableTheme,
    TwilightTheme,
    default_store,
)

# Concrete themes we expect ``default_store`` to carry. Listing them
# here once lets the parametrised structural tests below stay in sync
# with the catalog.
ALL_THEME_CLASSES = [
    LightTheme,
    DarkTheme,
    ClassicTheme,
    SakuraTheme,
    ForestTheme,
    OceanTheme,
    TwilightTheme,
    SolarizedDarkTheme,
]
# CSS variable keys every non-default theme is expected to cover. The
# Light theme is the explicit exception (it returns {} so we fall back
# to tokens.css).
REQUIRED_CSS_VARS = {
    "--bg", "--bg-elevated", "--bg-subtle", "--bg-hover",
    "--text", "--text-muted", "--text-soft",
    "--border", "--border-strong",
    "--primary-500", "--primary-700", "--primary-50", "--primary-100",
    "--accent-500", "--accent-700",
}


class TestConcreteThemes:
    """Spot-checks against specific themes. Bulk structural invariants
    live in the parametrised block lower down."""

    def test_light_theme_has_empty_override(self) -> None:
        """LightTheme deliberately overrides nothing — it IS the default."""
        assert LightTheme().css_variables() == {}

    def test_dark_theme_overrides_bg_to_dark(self) -> None:
        assert DarkTheme().css_variables()["--bg"] == "#0f172a"

    def test_classic_theme_uses_high_contrast_primary(self) -> None:
        assert ClassicTheme().css_variables()["--primary-700"] == "#0f172a"

    def test_sakura_theme_overrides_primary_to_pink(self) -> None:
        assert SakuraTheme().css_variables()["--primary-500"] == "#ec407a"

    def test_solarized_dark_matches_canonical_base03(self) -> None:
        """Solarized Dark's defining trait is its base03 background."""
        assert SolarizedDarkTheme().css_variables()["--bg"] == "#002b36"


class TestThemeStore:
    def test_default_store_lists_themes_in_documented_order(self) -> None:
        store = default_store()
        assert [t.name for t in store.themes] == [
            "light", "dark", "classic",
            "sakura", "forest", "ocean",
            "twilight", "solarized-dark",
        ]

    def test_default_returns_light_theme(self) -> None:
        assert isinstance(default_store().default(), LightTheme)

    def test_find_returns_match_or_none(self) -> None:
        store = default_store()
        assert store.find("dark").name == "dark"
        assert store.find("sakura").name == "sakura"
        assert store.find("solarized-dark").name == "solarized-dark"
        assert store.find("nonexistent") is None

    def test_empty_store_raises_on_default(self) -> None:
        with pytest.raises(ValueError, match="empty"):
            ThemeStore().default()


# ---------------------------------------------------------------------------
# Structural invariants — applied to every registered theme so adding a
# new one only requires extending ALL_THEME_CLASSES above.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("cls", ALL_THEME_CLASSES, ids=lambda c: c.__name__)
def test_each_theme_is_concrete_subclass(cls: type[TimetableTheme]) -> None:
    """Strategy compliance — every theme must implement the ABC."""
    assert issubclass(cls, TimetableTheme)
    instance = cls()
    assert isinstance(instance, TimetableTheme)


@pytest.mark.parametrize("cls", ALL_THEME_CLASSES, ids=lambda c: c.__name__)
def test_each_theme_has_display_metadata(cls: type[TimetableTheme]) -> None:
    """Picker UI needs a localized name + description per theme."""
    theme = cls()
    assert theme.name and theme.name != "abstract"
    assert theme.display_name
    assert theme.description


@pytest.mark.parametrize("cls", ALL_THEME_CLASSES, ids=lambda c: c.__name__)
def test_css_variable_keys_are_well_formed(cls: type[TimetableTheme]) -> None:
    """Override keys must use the ``--foo`` custom-property syntax so
    they actually take effect when injected into the style block."""
    for key in cls().css_variables():
        assert key.startswith("--"), f"{cls.__name__} emitted bad key {key!r}"


@pytest.mark.parametrize(
    "cls",
    [c for c in ALL_THEME_CLASSES if c is not LightTheme],
    ids=lambda c: c.__name__,
)
def test_non_default_themes_cover_required_variables(
    cls: type[TimetableTheme],
) -> None:
    """Every non-default theme overrides the full 15-variable palette.

    LightTheme is the explicit exception — it returns {} on purpose so
    the site falls through to tokens.css for the "default" look. Any
    other theme that doesn't override a slot leaks the default color
    into an otherwise themed page, which looks broken.
    """
    overridden = set(cls().css_variables().keys())
    missing = REQUIRED_CSS_VARS - overridden
    assert not missing, (
        f"{cls.__name__} missing CSS variables: {sorted(missing)}"
    )


def test_default_store_size_matches_class_registry() -> None:
    """``default_store`` and ``ALL_THEME_CLASSES`` must stay in lock-step
    so every registered class actually surfaces in the picker UI."""
    store_class_names = [type(t).__name__ for t in default_store().themes]
    registry_class_names = [c.__name__ for c in ALL_THEME_CLASSES]
    assert store_class_names == registry_class_names
