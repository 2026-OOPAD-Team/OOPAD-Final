"""Tests for the per-school cache manager."""
from __future__ import annotations

import pytest

from tools.scrapers.cache_manager import CacheManager


@pytest.fixture
def manager(tmp_path):
    return CacheManager(school_id="ntnu", base_dir=tmp_path)


class TestCacheManager:
    def test_requires_school_id(self, tmp_path):
        with pytest.raises(ValueError):
            CacheManager(school_id="", base_dir=tmp_path)

    def test_creates_per_school_directories(self, manager, tmp_path):
        assert (tmp_path / "ntnu" / "raw").is_dir()
        assert (tmp_path / "ntnu" / "staged").is_dir()

    def test_raw_file_path_includes_school_year_term(self, manager, tmp_path):
        path = manager.raw_file("114", "1", ext="xls")
        assert path == tmp_path / "ntnu" / "raw" / "ntnu_114_1.xls"

    def test_save_and_load_staged_roundtrip(self, manager):
        data = [{"code": "TEST", "name": "Test Course"}]
        saved = manager.save_staged("114", "1", data)
        assert saved.exists()
        assert saved.name == "ntnu_114_1.json"
        assert manager.load_staged("114", "1") == data

    def test_latest_staged_returns_most_recent_by_mtime(self, manager):
        """Latest-staged must be selected by mtime, not lexicographic order.

        We force explicit mtimes via os.utime so the test is independent
        of filesystem timestamp granularity (which on some Windows /
        WSL filesystems is 1-2 seconds).
        """
        import os

        first = manager.save_staged("113", "1", [{"v": 1}])
        second = manager.save_staged("113", "2", [{"v": 2}])

        # Make `first` newer than `second` by 10 seconds.
        os.utime(second, (1_000_000, 1_000_000))
        os.utime(first,  (1_000_010, 1_000_010))
        assert manager.latest_staged() == first

        # Flip: make `second` newer.
        os.utime(first,  (2_000_000, 2_000_000))
        os.utime(second, (2_000_010, 2_000_010))
        assert manager.latest_staged() == second

    def test_latest_staged_none_when_empty(self, manager):
        assert manager.latest_staged() is None

    def test_list_raw_filters_by_school_prefix(self, manager, tmp_path):
        # File belonging to ntnu
        ntnu_file = manager.raw_file("114", "1", ext="xls")
        ntnu_file.write_text("a")
        # File belonging to another school (shouldn't be returned)
        other = tmp_path / "ntnu" / "raw" / "ntu_114_1.xls"
        other.write_text("b")

        files = manager.list_raw(ext="xls")
        assert ntnu_file in files
        assert other not in files

    def test_school_isolation(self, tmp_path):
        ntnu = CacheManager(school_id="ntnu", base_dir=tmp_path)
        ntu = CacheManager(school_id="ntu", base_dir=tmp_path)
        ntnu.save_staged("114", "1", [{"src": "ntnu"}])
        ntu.save_staged("114", "1", [{"src": "ntu"}])

        assert ntnu.load_staged("114", "1") == [{"src": "ntnu"}]
        assert ntu.load_staged("114", "1") == [{"src": "ntu"}]
