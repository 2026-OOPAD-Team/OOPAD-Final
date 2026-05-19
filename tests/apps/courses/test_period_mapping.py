"""Smoke tests for the NTNU period-code -> int mapping used by SearchView."""
import pytest

from apps.courses.views import ALL_PERIODS, PERIOD_TO_INT


class TestPeriodMapping:
    @pytest.mark.parametrize("period, expected", [
        # Each grid label must round-trip to the same integer the seed
        # data uses for that period. Pre-fix this list was off-by-one
        # (e.g. "3" mapped to 4) and UC-1 grid filtering was silently
        # selecting the wrong courses.
        ("1", 1),
        ("2", 2),
        ("3", 3),
        ("9", 9),
        ("10", 10),
        ("A", 11),
        ("B", 12),
        ("C", 13),
        ("D", 14),
        ("E", 15),
    ])
    def test_known_codes_map_to_natural_period_number(self, period, expected):
        """NTNU 節次代碼 (1-10, A-E) 對應到 1-based int (1-15)，跟 seed_data 一致。"""
        assert PERIOD_TO_INT[period] == expected

    @pytest.mark.parametrize("period", ["0", "F", "X", "", "11", "12"])
    def test_unknown_codes_have_no_entry(self, period):
        """超出 NTNU 定義範圍的代碼不在 mapping 內。"""
        assert period not in PERIOD_TO_INT

    def test_covers_full_period_sequence(self):
        """Mapping 涵蓋全部 15 個 NTNU 節次。"""
        assert len(PERIOD_TO_INT) == 15
        assert set(PERIOD_TO_INT.keys()) == set(ALL_PERIODS)
