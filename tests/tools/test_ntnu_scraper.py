"""Unit tests for NTNU scraper parsing helpers.

These tests focus on the pure-Python parsing logic (timeslot strings,
campus detection, XLS -> standard-record mapping). The Playwright run()
workflow is integration-tested separately.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from tools.scrapers.ntnu import NTNUScraper


@pytest.fixture
def scraper():
    return NTNUScraper()


class TestParseTimeSlots:
    def test_basic_list(self, scraper):
        slots = scraper._parse_time_slots("一 3,4")
        assert slots == [
            {"day": 1, "period": "3"},
            {"day": 1, "period": "4"},
        ]

    def test_letter_period(self, scraper):
        slots = scraper._parse_time_slots("三 10,A")
        assert [s["period"] for s in slots] == ["10", "A"]

    def test_range_across_letter_boundary(self, scraper):
        slots = scraper._parse_time_slots("二 10-B")
        assert [s["period"] for s in slots] == ["10", "A", "B"]
        assert all(s["day"] == 2 for s in slots)

    def test_unknown_period_is_dropped(self, scraper):
        """Period codes outside the NTNU set must NOT enter the slot list.

        Earlier behavior was to keep the raw string as period_code; this
        caused the time-converter to silently skip the slot at import
        time and produce an offering with a missing timeslot.
        """
        slots = scraper._parse_time_slots("一 Z,2")
        # Z is unknown; 2 is valid -> only one slot.
        assert slots == [{"day": 1, "period": "2"}]

    def test_unknown_range_endpoints_drop_whole_range(self, scraper):
        slots = scraper._parse_time_slots("四 9-Z")
        assert slots == []

    def test_unparseable_string_returns_empty(self, scraper):
        assert scraper._parse_time_slots("nan") == []
        assert scraper._parse_time_slots("") == []
        assert scraper._parse_time_slots("週一 3") == []  # uses "週一" not "一"


class TestDetectCampus:
    def test_main_campus_via_keywords(self, scraper):
        assert scraper._detect_campus("本部 誠101") == "校本部"
        assert scraper._detect_campus("和平 教學A101") == "校本部"

    def test_gongguan(self, scraper):
        assert scraper._detect_campus("公館 S101") == "公館校區"

    def test_linkou(self, scraper):
        assert scraper._detect_campus("林口 教101") == "林口校區"

    def test_unknown_returns_empty(self, scraper):
        assert scraper._detect_campus("無資訊") == ""
        assert scraper._detect_campus("S204") == ""  # bare room, no hint


class TestToInt:
    """`_to_int` handles the various shapes pandas can produce for the
    `學分` column across XLS vs HTML readers and Excel locales."""

    @pytest.mark.parametrize("value, expected", [
        (3, 3),
        (3.0, 3),
        ("3", 3),
        ("3.0", 3),
        ("", 0),
        (None, 0),
        ("abc", 0),
    ])
    def test_coercion(self, scraper, value, expected):
        assert scraper._to_int(value) == expected


class TestMapToStandardFormat:
    """`_map_to_standard_format` converts raw NTNU rows into the
    CourseOffering record shape."""

    def _row(self, **overrides):
        base = {
            "開課序號": "9999",
            "開課代碼": "TEST101",
            "中文課程名稱": "測試課程",
            "英文課程名稱": "Test Course",
            "系所": "資工系",
            "學分": "3.0",       # string, common in read_html output
            "教師": "王老師",
            "必/選": "必",
            "限修人數": "50",
            "限修條件": "",
            "備註": "",
            "地點時間": "二 1-2 本部 誠101",
        }
        base.update(overrides)
        return base

    def test_handles_string_credits(self, scraper):
        records = scraper._map_to_standard_format([self._row()], "114-1")
        assert records[0]["credits"] == 3

    def test_category_mapping(self, scraper):
        for raw, expected in [("必", "required"), ("選", "elective"), ("通", "ge")]:
            records = scraper._map_to_standard_format(
                [self._row(**{"必/選": raw})], "114-1"
            )
            assert records[0]["category"] == expected

    def test_unknown_category_defaults_to_elective(self, scraper):
        records = scraper._map_to_standard_format(
            [self._row(**{"必/選": "其他"})], "114-1"
        )
        assert records[0]["category"] == "elective"

    def test_skips_rows_without_serial(self, scraper):
        records = scraper._map_to_standard_format(
            [self._row(**{"開課序號": ""})], "114-1"
        )
        assert records == []

    def test_extracts_timeslots_and_campus(self, scraper):
        records = scraper._map_to_standard_format([self._row()], "114-1")
        record = records[0]
        assert record["campus"] == "校本部"
        assert record["timeslots"] == [
            {"day": 2, "period": "1"},
            {"day": 2, "period": "2"},
        ]


class TestParseRaw:
    """`parse_raw` is the public entry point used by import_data."""

    @patch("pandas.read_html")
    def test_parses_via_read_html(self, mock_read_html, scraper):
        mock_df = MagicMock()
        mock_df.to_dict.return_value = [{
            "開課序號": "9999",
            "開課代碼": "TEST101",
            "中文課程名稱": "測試課程",
            "學分": 3,
            "教師": "張老師",
            "必/選": "必",
            "地點時間": "二 1-2 本部 誠101",
        }]
        mock_read_html.return_value = [mock_df]

        records = scraper.parse_raw("any_path.xls", "114-1")
        assert len(records) == 1
        assert records[0]["name"] == "測試課程"

    @patch("pandas.read_excel")
    @patch("pandas.read_html")
    def test_falls_back_to_read_excel(self, mock_read_html, mock_read_excel, scraper):
        mock_read_html.side_effect = ValueError("no tables")
        mock_df = MagicMock()
        mock_df.to_dict.return_value = [{
            "開課序號": "8888",
            "開課代碼": "FOO101",
            "中文課程名稱": "fallback",
            "學分": 2,
            "教師": "Y",
            "必/選": "選",
            "地點時間": "",
        }]
        mock_read_excel.return_value = mock_df

        records = scraper.parse_raw("any.xls", "114-1")
        assert records[0]["name"] == "fallback"

    @patch("pandas.read_excel")
    @patch("pandas.read_html")
    def test_raises_when_both_readers_fail(
        self, mock_read_html, mock_read_excel, scraper
    ):
        mock_read_html.side_effect = ValueError("no tables")
        mock_read_excel.side_effect = ValueError("not an excel file")
        with pytest.raises(RuntimeError, match="Could not parse"):
            scraper.parse_raw("any.xls", "114-1")
