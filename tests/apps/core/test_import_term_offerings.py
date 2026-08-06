"""Tests for the additive per-term offering importer.

``import_term_offerings`` is the only catalog write path that is safe to
run against a populated production database. The invariant it exists to
protect: an existing ``CourseRecord`` is never touched, because teachers
edit those rows through the app.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command
from django.forms.models import model_to_dict

from apps.core.models import (
    CourseOffering,
    CourseOfferingTimeSlot,
    CourseRecord,
    TeacherRecord,
)

COMMAND = "import_term_offerings"

# The committed payload the production run reads.
DATA_FILE = (
    Path(__file__).resolve().parents[3] / "data" / "offerings_ntnu_115_1.json.gz"
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _record(**overrides) -> dict:
    """One scraper record in the shape ``cache/<school>/staged/*.json`` uses."""
    base = {
        "serial_number": "1001",
        "course_code": "CSC0005",
        "name": "物件導向分析與設計",
        "english_name": "Object-Oriented Analysis and Design",
        "department": "資工系",
        "credits": 3,
        "teacher_name": "黃老師",
        "category": "required",
        "capacity": 60,
        "add_rule": "",
        "description": "",
        "classroom": "誠101",
        "campus": "校本部",
        "timeslots": [{"day": 2, "period": "3"}, {"day": 2, "period": "4"}],
    }
    base.update(overrides)
    return base


def _write_payload(path: Path, records: list[dict]) -> Path:
    """Write records as the gzipped JSON the command expects."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(records, fh, ensure_ascii=False, separators=(",", ":"))
    return path


def _run(path: Path, *extra: str, year: str = "115", term: str = "1") -> None:
    call_command(
        COMMAND,
        "--school", "ntnu",
        "--year", year,
        "--term", term,
        "--file", str(path),
        *extra,
    )


def _course_record_state(record: CourseRecord) -> dict:
    """Every stored field of a CourseRecord, for exact before/after diffing."""
    state = model_to_dict(record)
    state["pk"] = record.pk
    return state


def _snapshot() -> dict:
    """Catalog state keyed so two importers can be compared field by field.

    Primary keys and the auto timestamps are excluded: they differ between
    two runs by construction and say nothing about row shape.
    """
    records = {
        (r.school, r.code): {
            "name": r.name,
            "credits": r.credits,
            "category": r.category,
            "prereq_codes": r.prereq_codes,
            "teacher_email": r.teacher.email if r.teacher else None,
            "teacher_name": r.teacher.name if r.teacher else None,
            "classroom": r.classroom,
            "capacity": r.capacity,
            "add_rule": r.add_rule,
            "english_name": r.english_name,
            "description": r.description,
            "timeslots": r.timeslots,
        }
        for r in CourseRecord.objects.select_related("teacher")
    }
    offerings = {
        (o.school, o.year, o.term, o.serial_number): {
            "course_code": o.course_code,
            "name": o.name,
            "department": o.department,
            "credits": o.credits,
            "teacher_name": o.teacher_name,
            "category": o.category,
            "classroom": o.classroom,
            "campus": o.campus,
            "capacity": o.capacity,
            "add_rule": o.add_rule,
            "description": o.description,
            "english_name": o.english_name,
            "timeslots": sorted(
                (s.day, s.period_code, str(s.start_time), str(s.end_time))
                for s in o.timeslots.all()
            ),
        }
        for o in CourseOffering.objects.prefetch_related("timeslots")
    }
    teachers = {
        t.email: {"name": t.name, "school": t.school}
        for t in TeacherRecord.objects.all()
    }
    return {"records": records, "offerings": offerings, "teachers": teachers}


@pytest.fixture
def cache_root(tmp_path, monkeypatch):
    """Redirect the scraper CacheManager to a temp directory (see
    tests/apps/core/test_import_commands.py uses the same trick, so
    import_data can be run side by side with the additive importer)."""
    from tools.scrapers import cache_manager as cm_module

    original = cm_module.CacheManager.__init__

    def _init(self, school_id, base_dir=tmp_path):
        original(self, school_id=school_id, base_dir=base_dir)

    monkeypatch.setattr(cm_module.CacheManager, "__init__", _init)
    return tmp_path


# ---------------------------------------------------------------------------
# the core invariant: existing CourseRecord rows are never written
# ---------------------------------------------------------------------------
@pytest.mark.django_db
def test_existing_course_record_is_never_updated(tmp_path):
    """A teacher-edited catalog row survives the import untouched."""
    call_command("setup_schedules")
    edited = CourseRecord.objects.create(
        school="ntnu",
        code="CSC0005",
        name="物件導向分析與設計 (教師自訂名稱)",
        credits=3,
        category="required",
        capacity=45,
        classroom="教師改過的教室",
        english_name="Teacher edited",
        description="教師寫的課程說明",
        add_rule="教師自訂加選規則",
        timeslots=[{"day": 5, "period": 9}],
    )
    before = _course_record_state(edited)

    payload = _write_payload(tmp_path / "p.json.gz", [_record()])
    _run(payload)

    after = _course_record_state(CourseRecord.objects.get(pk=edited.pk))
    assert after == before, "import must not touch an existing CourseRecord"
    assert CourseRecord.objects.filter(school="ntnu", code="CSC0005").count() == 1

    # The new term's offering still lands.
    offering = CourseOffering.objects.get(
        school="ntnu", year=115, term=1, serial_number="1001",
    )
    assert offering.course_code == "CSC0005"
    assert offering.timeslots.count() == 2


@pytest.mark.django_db
def test_unseen_course_code_creates_a_course_record(tmp_path):
    call_command("setup_schedules")
    payload = _write_payload(tmp_path / "p.json.gz", [_record(course_code="NEW9001")])
    _run(payload)

    record = CourseRecord.objects.get(school="ntnu", code="NEW9001")
    assert record.name == "物件導向分析與設計"
    assert record.credits == 3
    assert record.capacity == 60
    assert record.teacher is not None
    assert record.teacher.name == "黃老師"
    assert record.timeslots[0]["period"] == 3
    assert record.timeslots[0]["start_time"] == "10:20"


@pytest.mark.django_db
def test_second_run_changes_nothing(tmp_path):
    """Re-running converges: no new rows, no field changes, no churn."""
    call_command("setup_schedules")
    payload = _write_payload(
        tmp_path / "p.json.gz",
        [_record(), _record(serial_number="1002", course_code="CSC0006")],
    )
    _run(payload)
    first = _snapshot()
    offering_pks = dict(
        CourseOffering.objects.values_list("serial_number", "pk"),
    )
    updated_at = dict(
        CourseOffering.objects.values_list("serial_number", "updated_at"),
    )

    _run(payload)

    assert _snapshot() == first
    assert dict(CourseOffering.objects.values_list("serial_number", "pk")) == offering_pks
    # An unchanged row must not be re-saved, or every redeploy churns
    # updated_at for the whole catalog.
    assert dict(
        CourseOffering.objects.values_list("serial_number", "updated_at"),
    ) == updated_at


@pytest.mark.django_db
def test_rows_are_indistinguishable_from_import_data(tmp_path, cache_root):
    """Same input through both importers must produce the same rows."""
    call_command("setup_schedules")
    records = [
        _record(),
        _record(
            serial_number="1002",
            course_code="BPM0013",
            name="生醫產業智財特論",
            category="elective",
            campus="公館校區",
            teacher_name="陳冬生、王二",
            add_rule="◎必須先修過【BPM0003 生技產品開發與智財管理】",
            timeslots=[{"day": 3, "period": "A"}, {"day": 3, "period": "0"}],
        ),
        _record(
            serial_number="1003",
            course_code="GEN1001",
            name="通識課",
            category="ge",
            campus="",
            teacher_name="",
            timeslots=[{"day": 1, "period": "Z"}],
        ),
    ]

    payload = _write_payload(tmp_path / "payload" / "p.json.gz", records)
    _run(payload)
    additive = _snapshot()

    CourseOfferingTimeSlot.objects.all().delete()
    CourseOffering.objects.all().delete()
    CourseRecord.objects.all().delete()
    TeacherRecord.objects.all().delete()

    school_dir = cache_root / "ntnu"
    (school_dir / "raw").mkdir(parents=True, exist_ok=True)
    (school_dir / "staged").mkdir(parents=True, exist_ok=True)
    (school_dir / "raw" / "ntnu_115_1.xls").write_bytes(b"dummy")
    (school_dir / "staged" / "ntnu_115_1.json").write_text(
        json.dumps(records, ensure_ascii=False), encoding="utf-8",
    )
    call_command("import_data", "--school", "ntnu")
    legacy = _snapshot()

    assert additive == legacy


@pytest.mark.django_db
def test_dry_run_writes_nothing_but_reports_the_plan(tmp_path, capsys):
    call_command("setup_schedules")
    CourseRecord.objects.create(
        school="ntnu", code="CSC0005", name="舊的", credits=3, category="required",
    )
    payload = _write_payload(
        tmp_path / "p.json.gz",
        [_record(), _record(serial_number="1002", course_code="NEW9001")],
    )

    _run(payload, "--dry-run")

    assert CourseOffering.objects.count() == 0
    assert CourseOfferingTimeSlot.objects.count() == 0
    assert TeacherRecord.objects.count() == 0
    assert CourseRecord.objects.count() == 1

    out = capsys.readouterr().out
    assert "dry run" in out
    assert "offerings created        2" in out
    assert "course records created   1" in out
    assert "course records untouched 1" in out


@pytest.mark.django_db
def test_real_run_reports_every_counter(tmp_path, capsys):
    call_command("setup_schedules")
    payload = _write_payload(
        tmp_path / "p.json.gz",
        [
            _record(),
            _record(
                serial_number="1002",
                course_code="CSC0006",
                timeslots=[{"day": 1, "period": "0"}, {"day": 1, "period": "Z"}],
            ),
        ],
    )
    _run(payload)
    out = capsys.readouterr().out

    assert "offerings created        2" in out
    assert "offerings updated        0" in out
    assert "offerings unchanged      0" in out
    assert "course records created   2" in out
    assert "course records untouched 0" in out
    assert "teachers created         1" in out
    assert "timeslots written        2" in out
    # Both dropped slots must be reported with their reason.
    assert "unknown period code (1)" in out
    assert "non-canonical period (1)" in out


@pytest.mark.django_db
def test_updated_offering_is_counted_and_rewritten(tmp_path, capsys):
    call_command("setup_schedules")
    payload = _write_payload(tmp_path / "p.json.gz", [_record()])
    _run(payload)
    capsys.readouterr()

    changed = _write_payload(
        tmp_path / "p2.json.gz",
        [_record(capacity=99, classroom="誠102", timeslots=[{"day": 2, "period": "3"}])],
    )
    _run(changed)
    out = capsys.readouterr().out

    offering = CourseOffering.objects.get(serial_number="1001")
    assert offering.capacity == 99
    assert offering.classroom == "誠102"
    assert offering.timeslots.count() == 1
    assert "offerings created        0" in out
    assert "offerings updated        1" in out


@pytest.mark.django_db
def test_record_missing_required_fields_is_skipped_with_a_reason(tmp_path, capsys):
    call_command("setup_schedules")
    payload = _write_payload(
        tmp_path / "p.json.gz",
        [_record(), {"serial_number": "2002", "name": "沒有課號"}],
    )
    _run(payload)
    out = capsys.readouterr().out

    assert CourseOffering.objects.count() == 1
    assert "skipped records          1" in out
    assert "missing course_code" in out


@pytest.mark.django_db
def test_duplicate_course_code_creates_the_record_once(tmp_path):
    """3243 offerings share 2372 codes; the first one wins, deterministically."""
    call_command("setup_schedules")
    payload = _write_payload(
        tmp_path / "p.json.gz",
        [
            _record(serial_number="1001", name="第一班"),
            _record(serial_number="1002", name="第二班", capacity=10),
        ],
    )
    _run(payload)

    assert CourseOffering.objects.count() == 2
    record = CourseRecord.objects.get(school="ntnu", code="CSC0005")
    assert record.name == "第一班"
    assert record.capacity == 60


@pytest.mark.django_db
def test_missing_data_file_raises_command_error(tmp_path):
    call_command("setup_schedules")
    with pytest.raises(CommandError, match="找不到"):
        _run(tmp_path / "does-not-exist.json.gz")


@pytest.mark.django_db
def test_missing_period_schedules_points_at_setup_schedules(tmp_path):
    payload = _write_payload(tmp_path / "p.json.gz", [_record()])
    with pytest.raises(CommandError, match="setup_schedules"):
        _run(payload)


@pytest.mark.django_db
def test_plain_json_file_is_accepted(tmp_path):
    call_command("setup_schedules")
    plain = tmp_path / "p.json"
    plain.write_text(json.dumps([_record()], ensure_ascii=False), encoding="utf-8")
    _run(plain)
    assert CourseOffering.objects.filter(serial_number="1001").exists()


# ---------------------------------------------------------------------------
# the committed payload
# ---------------------------------------------------------------------------
def test_committed_115_1_payload_is_present_and_well_formed():
    assert DATA_FILE.exists(), f"missing committed payload: {DATA_FILE}"
    with gzip.open(DATA_FILE, "rt", encoding="utf-8") as fh:
        records = json.load(fh)

    assert isinstance(records, list)
    assert len(records) == 3243
    serials = {r["serial_number"] for r in records}
    assert len(serials) == len(records), "serial_number must key the term uniquely"
    required_keys = {"serial_number", "course_code", "name", "credits", "category"}
    assert all(required_keys <= set(r) for r in records)


def test_committed_payload_fits_every_model_column():
    """Postgres enforces max_length; SQLite does not. Guard the overflow."""
    with gzip.open(DATA_FILE, "rt", encoding="utf-8") as fh:
        records = json.load(fh)

    limits = {
        "serial_number": CourseOffering._meta.get_field("serial_number").max_length,
        "course_code": CourseOffering._meta.get_field("course_code").max_length,
        "name": CourseOffering._meta.get_field("name").max_length,
        "department": CourseOffering._meta.get_field("department").max_length,
        "teacher_name": CourseOffering._meta.get_field("teacher_name").max_length,
        "category": CourseOffering._meta.get_field("category").max_length,
        "classroom": CourseOffering._meta.get_field("classroom").max_length,
        "campus": CourseOffering._meta.get_field("campus").max_length,
        "english_name": CourseOffering._meta.get_field("english_name").max_length,
    }
    overflows = [
        (field, len(value), limit)
        for record in records
        for field, limit in limits.items()
        if isinstance(value := record.get(field, ""), str) and len(value) > limit
    ]
    assert overflows == []
    # PositiveSmallIntegerField tops out at 32767 on Postgres.
    assert max(r.get("capacity") or 0 for r in records) <= 32767
    assert max(r.get("credits") or 0 for r in records) <= 32767
