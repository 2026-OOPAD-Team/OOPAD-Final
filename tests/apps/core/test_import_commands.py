import json
import unittest
from unittest.mock import MagicMock, patch

import pytest
from django.core.management import call_command

from apps.core.models import CourseOffering, CourseOfferingTimeSlot, SchoolPeriodSchedule


@pytest.mark.django_db
def test_setup_schedules_command():
    """測試節次定義初始化指令"""
    call_command("setup_schedules")

    # 驗證是否建立了校本部與林口校區的資料
    assert SchoolPeriodSchedule.objects.filter(school="ntnu", campus="校本部").exists()
    assert SchoolPeriodSchedule.objects.filter(school="ntnu", campus="林口校區").exists()

    # 驗證林口校區第 1 節的時間是否正確 (08:00)
    linkou_p1 = SchoolPeriodSchedule.objects.get(school="ntnu", campus="林口校區", period_code="1")
    assert linkou_p1.start_time.strftime("%H:%M") == "08:00"

@pytest.mark.django_db
@patch("tools.scrapers.ntnu.NTNUScraper._parse_xls")
def test_import_data_command(mock_parse):
    """測試資料匯入指令"""
    # 1. 先準備節次定義表 (重要：否則 TimeConverter 會報錯)
    call_command("setup_schedules")

    # 2. 模擬爬蟲解析出的資料
    mock_parse.return_value = [
        {
            "serial_number": "9999",
            "course_code": "TEST101",
            "name": "測試課程",
            "credits": 3.0,
            "teacher_name": "王老師",
            "department": "資工系",
            "category": "必修",
            "classroom": "本部 誠101",
            "campus": "校本部",
            "capacity": 50,
            "add_rule": "1",
            "description": "測試用",
            "timeslots": [{"day": 1, "period": "1"}]
        }
    ]

    # 3. 執行匯入 (假設 cache/raw 下有對應名稱的 dummy 檔案)
    with patch("pathlib.Path.glob") as mock_glob:
        mock_file = MagicMock()
        mock_file.stem = "ntnu_114_1"
        mock_glob.return_value = [mock_file]

        # 使用 --reparse 強制使用 mock_parse 的回傳值，而非讀取硬碟中的 JSON
        call_command("import_data", school="ntnu", reparse=True)

    # 4. 驗證資料庫結果
    offering = CourseOffering.objects.get(serial_number="9999")
    assert offering.name == "測試課程"
    assert offering.campus == "校本部"

    # 驗證時段是否正確帶入絕對時間 (校本部第 1 節應為 08:10)
    slot = CourseOfferingTimeSlot.objects.get(offering=offering)
    assert slot.start_time.strftime("%H:%M") == "08:10"

@pytest.mark.django_db
@patch("pathlib.Path.exists")
def test_import_data_prereq_parsing(mock_exists):
    """測試資料匯入指令中的擋修規則解析 (XLS -> JSON -> DB 流程)"""
    call_command("setup_schedules")

    mock_exists.return_value = True  # 模擬 JSON 已存在

    # 模擬讀取的 JSON 資料
    mock_json_data = [
        {
            "serial_number": "8888",
            "course_code": "BPM0013",
            "name": "生醫產業智財特論",
            "credits": 3.0,
            "teacher_name": "陳冬生",
            "department": "生醫學位學程",
            "category": "elective",
            "classroom": "S204",
            "campus": "公館校區",
            "capacity": 50,
            "add_rule": (
                "◎必須先修過【BPM0003 生技產品開發與智財管理】、"
                "【BPM0004 生醫產業研發管理】 ◎課程不開放上修"
            ),
            "description": "",
            "timeslots": []
        }
    ]

    with patch("pathlib.Path.glob") as mock_glob, \
         patch("builtins.open", unittest.mock.mock_open(read_data=json.dumps(mock_json_data))):

        mock_file = MagicMock()
        mock_file.stem = "ntnu_114_1"
        mock_glob.return_value = [mock_file]

        call_command("import_data", school="ntnu")

    # 驗證 CourseRecord 是否正確建立並解析出 prereq_codes
    from apps.core.models import CourseRecord
    course_record = CourseRecord.objects.get(code="BPM0013")
    assert course_record.prereq_codes == ["BPM0003", "BPM0004"]

