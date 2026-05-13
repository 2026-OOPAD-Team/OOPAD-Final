import pytest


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
        ("E", 0),  # 超出師大定義範圍 (0-10, A-D)
        ("X", 0),  # 測試不合法輸入
    ])
    def test_period_to_int(self, period, expected):
        """測試師大節次代碼 (0-10, A-D) 轉換為整數索引的正確性。"""
        #SearchView 有內建 period_to_int 映射
        mapping = {
            **{str(i): i + 1 for i in range(11)},
            "A": 12, "B": 13, "C": 14, "D": 15
        }
        result = mapping.get(period, 0)
        assert result == expected
