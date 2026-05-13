from unittest.mock import MagicMock, patch

import pytest

from tools.scrapers.ntnu import NTNUScraper


@pytest.fixture
def scraper():
    return NTNUScraper()

def test_parse_time_slots_simple(scraper):
    """測試基本節次解析"""
    # 範例：週一 第 3, 4 節
    slots = scraper._parse_time_slots("一 3,4")
    assert len(slots) == 2
    assert slots[0] == {"day": 1, "period": "3"}
    assert slots[1] == {"day": 1, "period": "4"}

def test_parse_time_slots_complex_range(scraper):
    """測試字母節次與跨節次解析 (如 10-A)"""
    slots = scraper._parse_time_slots("三 10,A")
    assert len(slots) == 2
    assert slots[0]["period"] == "10"
    assert slots[1]["period"] == "A"

def test_campus_detection(scraper):
    """測試校區偵測邏輯"""
    assert scraper._detect_campus("本部 誠101") == "校本部"
    assert scraper._detect_campus("公館 S101") == "公館校區"
    assert scraper._detect_campus("林口 教101") == "林口校區"
    assert scraper._detect_campus("無資訊") == ""

@patch("pandas.read_html")
@patch("xlrd.open_workbook")
def test_xls_parsing_integration(mock_open, mock_read_html, scraper):
    """模擬 Excel 解析流程，修正檔案讀取問題"""
    # 模擬 pandas 的回傳 (DataFrame list)
    mock_df = MagicMock()
    mock_df.to_dict.return_value = [
        {
            "開課序號": "9999",
            "開課代碼": "TEST101",
            "中文課程名稱": "測試課程",
            "學分": 3,
            "教師": "張老師",
            "必/選": "必",
            "地點時間": "二 1-2 和平101"
        }
    ]
    mock_read_html.return_value = [mock_df]

    # 模擬 Sheet 物件
    mock_sheet = MagicMock()
    mock_sheet.nrows = 2
    # 定義第 1 列 (資料列)
    mock_sheet.row_values.side_effect = [
        [],  # header (skip)
        [
            "1141", "9999", "TEST101", "測試課程", 3.0, "張老師",
            "必修", "二 1,2", "本部 誠101", 50, "1", "描述"
        ]
    ]

    mock_book = MagicMock()
    mock_book.sheet_by_index.return_value = mock_sheet
    mock_open.return_value = mock_book

    # 執行解析
    records = scraper._parse_xls("any_path.xls", "114-1")

    assert len(records) == 1
    assert records[0]["name"] == "測試課程"

