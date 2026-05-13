"""Smoke tests for the NTNU period-code -> int mapping used by SearchView."""
import pytest

from apps.courses.views import ALL_PERIODS, PERIOD_TO_INT


class TestPeriodMapping:
    @pytest.mark.parametrize("period, expected", [
        ("0", 1),
        ("1", 2),
        ("9", 10),
        ("10", 11),
        ("A", 12),
        ("B", 13),
        ("C", 14),
        ("D", 15),
    ])
    def test_known_codes_map_to_one_based_index(self, period, expected):
        """NTNU 節次代碼 (0-10, A-D) 對應到 1-based int (1-15)。"""
        assert PERIOD_TO_INT[period] == expected

    @pytest.mark.parametrize("period", ["E", "X", "", "11", "12"])
    def test_unknown_codes_have_no_entry(self, period):
        """超出 NTNU 定義範圍的代碼不在 mapping 內。"""
        assert period not in PERIOD_TO_INT

    def test_covers_full_period_sequence(self):
        """Mapping 涵蓋全部 15 個 NTNU 節次。"""
        assert len(PERIOD_TO_INT) == 15
        assert set(PERIOD_TO_INT.keys()) == set(ALL_PERIODS)
