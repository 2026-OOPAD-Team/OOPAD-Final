"""Per-school filesystem cache for scraper raw and staged data.

Layout::

    cache/
    └── <school_id>/
        ├── raw/      # original downloaded files (xls / html / etc.)
        └── staged/   # normalized JSON ready for import

Callers always go through `CacheManager` instead of hardcoding paths so
that a single source decides the layout and so that each school's data
is fully isolated.
"""
from __future__ import annotations

import json
from pathlib import Path


class CacheManager:
    """Manage the scraper cache directory for a single school."""

    def __init__(self, school_id: str, base_dir: str | Path = "cache") -> None:
        if not school_id:
            raise ValueError("school_id is required")
        self.school_id = school_id
        self.base_path = Path(base_dir)
        self.raw_path = self.base_path / school_id / "raw"
        self.staged_path = self.base_path / school_id / "staged"
        self._ensure_dirs()

    def _ensure_dirs(self) -> None:
        self.raw_path.mkdir(parents=True, exist_ok=True)
        self.staged_path.mkdir(parents=True, exist_ok=True)

    def raw_file(self, year: str, term: str, ext: str = "xls") -> Path:
        """Path where the raw downloaded file for a semester should live."""
        return self.raw_path / f"{self.school_id}_{year}_{term}.{ext}"

    def staged_file(self, year: str, term: str) -> Path:
        """Path where the normalized JSON for a semester should live."""
        return self.staged_path / f"{self.school_id}_{year}_{term}.json"

    def list_raw(self, ext: str = "xls") -> list[Path]:
        """Return all raw files for this school, sorted by modification time."""
        return sorted(
            self.raw_path.glob(f"{self.school_id}_*.{ext}"),
            key=lambda p: p.stat().st_mtime,
        )

    def save_staged(self, year: str, term: str, data: list) -> Path:
        """Write normalized JSON data for a semester and return the path."""
        path = self.staged_file(year, term)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return path

    def load_staged(self, year: str, term: str) -> list[dict]:
        """Read previously staged JSON for a semester."""
        path = self.staged_file(year, term)
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def latest_staged(self) -> Path | None:
        """Return the most recently modified staged file, or None."""
        files = list(self.staged_path.glob(f"{self.school_id}_*.json"))
        if not files:
            return None
        return max(files, key=lambda p: p.stat().st_mtime)
