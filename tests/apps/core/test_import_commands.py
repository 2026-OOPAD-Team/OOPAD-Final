"""Tests for setup_schedules and import_data management commands."""
from __future__ import annotations

import json

import pytest
from django.core.management import CommandError, call_command

from apps.core.management.commands.import_data import _parse_prereq_codes
from apps.core.models import (
    CourseOffering,
    CourseOfferingTimeSlot,
    CourseRecord,
    SchoolPeriodSchedule,
)


# ---------------------------------------------------------------------------
# setup_schedules
# ---------------------------------------------------------------------------
@pytest.mark.django_db
def test_setup_schedules_seeds_both_campuses():
    call_command("setup_schedules")
    assert SchoolPeriodSchedule.objects.filter(
        school="ntnu", campus="校本部"
    ).exists()
    assert SchoolPeriodSchedule.objects.filter(
        school="ntnu", campus="林口校區"
    ).exists()

    linkou_p1 = SchoolPeriodSchedule.objects.get(
        school="ntnu", campus="林口校區", period_code="1"
    )
    assert linkou_p1.start_time.strftime("%H:%M") == "08:00"


@pytest.mark.django_db
def test_setup_schedules_idempotent():
    call_command("setup_schedules")
    first = SchoolPeriodSchedule.objects.count()
    call_command("setup_schedules")
    assert SchoolPeriodSchedule.objects.count() == first


@pytest.mark.django_db
def test_setup_schedules_rejects_unsupported_school():
    # Django wraps argparse's invalid-choice error as CommandError.
    with pytest.raises(CommandError, match="invalid choice"):
        call_command("setup_schedules", "--school", "made-up")


# ---------------------------------------------------------------------------
# _parse_prereq_codes
# ---------------------------------------------------------------------------
class TestParsePrereqCodes:
    def test_extracts_codes_from_prereq_clause(self):
        rule = (
            "◎必須先修過【BPM0003 生技產品開發與智財管理】、"
            "【BPM0004 生醫產業研發管理】 ◎課程不開放上修"
        )
        assert _parse_prereq_codes(rule) == ["BPM0003", "BPM0004"]

    def test_empty_string_returns_empty(self):
        assert _parse_prereq_codes("") == []
        assert _parse_prereq_codes(None) == []

    def test_ignores_brackets_outside_prereq_context(self):
        """Non-prereq 【...】 should NOT be mined as course codes."""
        rule = "◎課程不開放上修 ◎【提醒】請自備電腦 ◎限大三以上修課"
        assert _parse_prereq_codes(rule) == []

    def test_skips_non_letter_prefix_codes(self):
        """Pure numeric or chinese bracket content shouldn't match the regex."""
        rule = "◎必須先修過【1234 課程】、【中文名稱】"
        assert _parse_prereq_codes(rule) == []

    def test_deduplicates(self):
        rule = (
            "◎必須先修過【BPM0003 生技】、【BPM0003 生技】"
            "◎預修過【BPM0003 生技】"
        )
        assert _parse_prereq_codes(rule) == ["BPM0003"]

    def test_mixes_xianxiu_and_yuxiu_clauses(self):
        rule = (
            "◎必須先修過【BPM0003 A】"
            "◎預修【BPM0004 B】"
            "◎課程不開放上修【XYZ0001 C】"
        )
        assert _parse_prereq_codes(rule) == ["BPM0003", "BPM0004"]


# ---------------------------------------------------------------------------
# import_data
# ---------------------------------------------------------------------------
@pytest.fixture
def cache_root(tmp_path, monkeypatch):
    """Redirect the scraper CacheManager to a temp directory.

    `CacheManager` resolves paths relative to its base_dir, which the
    management commands construct with the default "cache". We patch
    the default so each test gets an isolated FS root.
    """
    from tools.scrapers import cache_manager as cm_module

    original = cm_module.CacheManager.__init__

    def _init(self, school_id, base_dir=tmp_path):
        original(self, school_id=school_id, base_dir=base_dir)

    monkeypatch.setattr(cm_module.CacheManager, "__init__", _init)
    return tmp_path


@pytest.mark.django_db
def test_import_data_no_files_warns_and_returns(cache_root):
    call_command("setup_schedules")
    # No raw files written -> command should log a warning and not crash.
    call_command("import_data", "--school", "ntnu")
    assert CourseOffering.objects.count() == 0


@pytest.mark.django_db
def test_import_data_full_flow_via_staged_json(cache_root):
    """When staged JSON exists, import_data should pick it up directly."""
    call_command("setup_schedules")

    # Set up a fake raw file (just to satisfy list_raw) and matching
    # staged JSON that import_data should consume.
    school_dir = cache_root / "ntnu"
    (school_dir / "raw").mkdir(parents=True, exist_ok=True)
    (school_dir / "staged").mkdir(parents=True, exist_ok=True)
    (school_dir / "raw" / "ntnu_114_1.xls").write_bytes(b"dummy")

    staged_data = [{
        "serial_number": "9999",
        "course_code": "TEST101",
        "name": "測試課程",
        "english_name": "",
        "credits": 3,
        "teacher_name": "王老師",
        "department": "資工系",
        "category": "required",
        "classroom": "本部 誠101",
        "campus": "校本部",
        "capacity": 50,
        "add_rule": "",
        "description": "",
        "timeslots": [{"day": 1, "period": "1"}, {"day": 1, "period": "2"}],
    }]
    (school_dir / "staged" / "ntnu_114_1.json").write_text(
        json.dumps(staged_data, ensure_ascii=False), encoding="utf-8"
    )

    call_command("import_data", "--school", "ntnu")

    offering = CourseOffering.objects.get(serial_number="9999")
    assert offering.name == "測試課程"
    assert offering.campus == "校本部"

    slots = CourseOfferingTimeSlot.objects.filter(offering=offering).order_by(
        "period_code"
    )
    assert slots.count() == 2
    # 校本部 period 1 -> 08:10.
    assert slots.first().start_time.strftime("%H:%M") == "08:10"

    # CourseRecord catalog row is created with the parsed metadata.
    record = CourseRecord.objects.get(code="TEST101")
    assert record.name == "測試課程"
    assert record.credits == 3


@pytest.mark.django_db
def test_import_data_drops_unknown_period_silently(cache_root):
    """Unknown period codes get skipped, but the offering still imports."""
    call_command("setup_schedules")

    school_dir = cache_root / "ntnu"
    school_dir.mkdir(parents=True, exist_ok=True)
    (school_dir / "raw").mkdir(parents=True, exist_ok=True)
    (school_dir / "staged").mkdir(parents=True, exist_ok=True)
    (school_dir / "raw" / "ntnu_114_1.xls").write_bytes(b"dummy")

    staged = [{
        "serial_number": "8888",
        "course_code": "WEIRD101",
        "name": "怪課",
        "english_name": "",
        "credits": 3,
        "teacher_name": "X",
        "department": "",
        "category": "elective",
        "classroom": "S204",
        "campus": "",  # unknown campus falls back to default
        "capacity": 0,
        "add_rule": "",
        "description": "",
        "timeslots": [
            {"day": 1, "period": "1"},     # valid
            {"day": 2, "period": "Z"},     # unknown -> dropped
        ],
    }]
    (school_dir / "staged" / "ntnu_114_1.json").write_text(
        json.dumps(staged, ensure_ascii=False), encoding="utf-8"
    )

    call_command("import_data", "--school", "ntnu")

    offering = CourseOffering.objects.get(serial_number="8888")
    assert CourseOfferingTimeSlot.objects.filter(offering=offering).count() == 1


@pytest.mark.django_db
def test_import_data_parses_prereqs_into_courserecord(cache_root):
    call_command("setup_schedules")

    school_dir = cache_root / "ntnu"
    school_dir.mkdir(parents=True, exist_ok=True)
    (school_dir / "raw").mkdir(parents=True, exist_ok=True)
    (school_dir / "staged").mkdir(parents=True, exist_ok=True)
    (school_dir / "raw" / "ntnu_114_1.xls").write_bytes(b"dummy")

    staged = [{
        "serial_number": "7777",
        "course_code": "BPM0013",
        "name": "生醫產業智財特論",
        "english_name": "",
        "credits": 3,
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
        "timeslots": [],
    }]
    (school_dir / "staged" / "ntnu_114_1.json").write_text(
        json.dumps(staged, ensure_ascii=False), encoding="utf-8"
    )

    call_command("import_data", "--school", "ntnu")

    record = CourseRecord.objects.get(code="BPM0013")
    assert record.prereq_codes == ["BPM0003", "BPM0004"]


@pytest.mark.django_db
def test_import_data_unsupported_school_errors(cache_root):
    call_command("setup_schedules")
    with pytest.raises(CommandError):
        call_command("import_data", "--school", "made-up")


@pytest.mark.django_db
def test_import_data_without_schedules_seeded_errors(cache_root):
    """TimeConverter must surface a clear error when seeds are missing."""
    # Don't call setup_schedules. Even with no raw files, the converter
    # is initialized eagerly inside handle(), so we should get a hint
    # about running setup_schedules first.
    with pytest.raises(CommandError, match="setup_schedules"):
        call_command("import_data", "--school", "ntnu")
