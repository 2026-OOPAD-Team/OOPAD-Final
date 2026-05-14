"""Scraper registry.

Each supported school has a concrete `BaseScraper` subclass registered
here. Callers should use `get_scraper(school_id)` instead of importing
scrapers directly so that dispatch logic stays in one place.

Concrete scraper modules are imported lazily so that environments
without optional dependencies (playwright, pandas, etc.) can still load
the package — only the school they actually use will be imported.
"""
from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tools.scrapers.base import BaseScraper

# (school_id) -> (module_path, class_name)
_REGISTRY: dict[str, tuple[str, str]] = {
    "ntnu": ("tools.scrapers.ntnu", "NTNUScraper"),
}


def supported_schools() -> list[str]:
    """List of school_id values that have a scraper implementation."""
    return sorted(_REGISTRY.keys())


def get_scraper(school_id: str) -> BaseScraper:
    """Return a scraper instance for the given school_id.

    Raises ValueError when the school is not supported so callers can
    surface a clear error message instead of an AttributeError further
    down the stack.
    """
    try:
        module_path, class_name = _REGISTRY[school_id]
    except KeyError as exc:
        raise ValueError(
            f"Unsupported school_id: {school_id!r}. "
            f"Supported: {supported_schools()}"
        ) from exc
    module = importlib.import_module(module_path)
    return getattr(module, class_name)()


__all__ = [
    "get_scraper",
    "supported_schools",
]
