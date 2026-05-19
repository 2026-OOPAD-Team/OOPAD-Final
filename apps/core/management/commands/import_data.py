"""Import staged scraper data into CourseOffering / CourseRecord tables.

Pipeline::

    cache/<school>/raw/<school>_<year>_<term>.xls
              |
              |  scraper.parse_raw()
              v
    cache/<school>/staged/<school>_<year>_<term>.json
              |
              |  this command
              v
    CourseOffering + CourseOfferingTimeSlot + CourseRecord rows

By default, JSON staging output is reused; pass `--reparse` to force a
re-parse from the raw XLS.
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import time as dt_time

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core.models import (
    CourseOffering,
    CourseOfferingTimeSlot,
    CourseRecord,
    SchoolPeriodSchedule,
    TeacherRecord,
)
from tools.scrapers import get_scraper, supported_schools
from tools.scrapers.cache_manager import CacheManager

logger = logging.getLogger(__name__)

# NTNU course codes look like BPM0003, CSC0005, EDU0011 — letter prefix
# followed by digits, optionally with a trailing letter suffix. Anchored
# inside 【...】 followed by whitespace so we don't pick up arbitrary
# bracketed labels like 【提醒】 or 【課程說明】.
_PREREQ_CODE_RE = re.compile(r"【([A-Z][A-Z0-9]{2,9})\s")
# We only mine codes from clauses that explicitly mention a prereq
# relationship — NTNU's 限修條件 mixes prereq lines with unrelated rules
# like "課程不開放上修" or "限本系修課".
_PREREQ_KEYWORDS = ("先修", "預修")


def _parse_prereq_codes(add_rule: str) -> list[str]:
    """Extract prerequisite course codes from NTNU 限修條件 text."""
    if not add_rule:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for clause in add_rule.split("◎"):
        if not any(kw in clause for kw in _PREREQ_KEYWORDS):
            continue
        for code in _PREREQ_CODE_RE.findall(clause):
            if code not in seen:
                seen.add(code)
                result.append(code)
    return result


# Multiple-instructor separators commonly seen in scraped NTNU rosters.
# Splitting on these gives us the primary teacher; co-instructors are
# preserved in CourseOffering.teacher_name for the offerings table.
_TEACHER_SPLIT_RE = re.compile(r"[、,，/／;；\s]+")


def _primary_teacher_name(raw: str) -> str:
    """Pick the first teacher from a possibly multi-name string."""
    if not raw:
        return ""
    parts = [p.strip() for p in _TEACHER_SPLIT_RE.split(raw) if p.strip()]
    return parts[0] if parts else ""


def _teacher_email(name: str, school: str) -> str:
    """Synthesize a stable placeholder email for a scraped teacher.

    ``TeacherRecord.email`` is the unique key in our schema, but the
    scraper output only carries a free-text name (sometimes in Chinese
    or with co-instructor decoration). We hash the (school, name) pair
    so:

    - the same (school, name) always maps to the same row, making the
      command idempotent across re-runs;
    - two schools that happen to share a teacher name still get
      distinct rows (no cross-school collision);
    - the synthetic local-part is ASCII so it satisfies
      ``EmailField`` validation, which rejects Chinese characters.
    """
    digest = hashlib.sha1(
        f"{school}|{name}".encode(),
    ).hexdigest()[:12]
    return f"{digest}@scraped.{school}.edu.tw"


def _get_or_create_teacher(name: str, school: str) -> TeacherRecord | None:
    """Upsert a TeacherRecord keyed by the synthetic email.

    Returns None when the scraper produced no teacher name — the
    CourseRecord then leaves teacher = NULL, which the model already
    permits.
    """
    primary = _primary_teacher_name(name)
    if not primary:
        return None
    email = _teacher_email(primary, school)
    record, _ = TeacherRecord.objects.update_or_create(
        email=email,
        defaults={
            "name": primary,
            "school": school,
        },
    )
    return record


class TimeConverter:
    """Maps (campus, period_code) -> (start_time, end_time) for a school.

    Also exposes ``code_to_int(period_code)`` which gives the 1-based
    period index used by ``domain.core.TimeSlot.period`` and by
    ``CourseRecord.timeslots`` JSON. The index is derived from the
    chronological order of periods within the default campus so it
    stays stable as long as new periods get inserted with their proper
    times (e.g. adding an early "0" period at 07:10 would shift the
    existing indices — that is the desired behavior because seed data
    is regenerated from the same source).
    """

    def __init__(self, school: str):
        self.school = school
        self.cache: dict[tuple[str, str], tuple[dt_time, dt_time]] = {}
        for s in SchoolPeriodSchedule.objects.filter(school=school):
            self.cache[(s.campus, s.period_code)] = (s.start_time, s.end_time)
        if not self.cache:
            raise CommandError(
                f"資料庫中找不到學校 {school!r} 的節次定義。"
                "請先執行 `python manage.py setup_schedules`。"
            )
        # Build the canonical period_code → 1-based int from the
        # default campus (campus=""), sorted by start_time. Schools
        # that only seed a non-empty campus will still get a sensible
        # ordering from whichever rows exist.
        default_rows = [
            (code, start, end)
            for (campus, code), (start, end) in self.cache.items()
            if campus == ""
        ]
        if not default_rows:
            # Fall back to whichever campus has the most rows.
            counts: dict[str, int] = {}
            for campus, _code in self.cache:
                counts[campus] = counts.get(campus, 0) + 1
            preferred = max(counts, key=counts.get)
            default_rows = [
                (code, start, end)
                for (campus, code), (start, end) in self.cache.items()
                if campus == preferred
            ]
        # Period code "0" (e.g. NTNU's 07:10-08:00 early-bird hour) is
        # an auxiliary slot that historically does NOT count toward
        # the 1..15 period integer used elsewhere in the codebase
        # (apps/courses/views.PERIOD_TO_INT, seed_data). Exclude it
        # from the integer mapping so periods 1..10 + A..E still map
        # to 1..15 for NTNU. The wall-clock for "0" stays available
        # via ``get_times`` for any caller that needs it.
        default_rows = [row for row in default_rows if row[0] != "0"]
        default_rows.sort(key=lambda row: row[1])
        self._code_to_int = {
            code: idx + 1 for idx, (code, _s, _e) in enumerate(default_rows)
        }

    def get_times(
        self, campus: str, period_code: str
    ) -> tuple[dt_time, dt_time]:
        # Prefer exact campus match; fall back to the school-wide default
        # registered under campus="".
        if (campus, period_code) in self.cache:
            return self.cache[(campus, period_code)]
        if ("", period_code) in self.cache:
            return self.cache[("", period_code)]
        raise ValueError(
            f"學校 {self.school!r} 校區 {campus!r} 未定義節次 {period_code!r}。"
        )

    def code_to_int(self, period_code: str) -> int:
        """Return the 1-based period index for the school.

        Raises ``ValueError`` when the code is unknown so callers do
        not silently emit ``period=0`` rows that violate the
        ``1 <= period <= 15`` invariant on ``TimeSlot``.
        """
        try:
            return self._code_to_int[period_code]
        except KeyError as exc:
            raise ValueError(
                f"學校 {self.school!r} 未定義節次代碼 {period_code!r}，"
                "無法產生 TimeSlot.period 整數。"
            ) from exc


class Command(BaseCommand):
    help = "Import staged scraper data into CourseOffering tables."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--school",
            type=str,
            default="ntnu",
            help=f"Target school_id. Supported: {supported_schools()}",
        )
        parser.add_argument(
            "--reparse",
            action="store_true",
            help="Force re-parse raw XLS into JSON (overrides staged cache).",
        )

    def handle(self, *args, **options) -> None:
        school_id: str = options["school"]
        reparse: bool = options["reparse"]

        try:
            scraper = get_scraper(school_id)
        except ValueError as e:
            raise CommandError(str(e)) from e

        converter = TimeConverter(school_id)
        cache_manager = CacheManager(school_id=school_id)
        raw_files = cache_manager.list_raw(ext="xls")

        if not raw_files:
            self.stdout.write(self.style.WARNING(
                f"找不到 {school_id} 的原始 XLS 檔案 (路徑: {cache_manager.raw_path})。"
            ))
            return

        for raw_path in raw_files:
            parts = raw_path.stem.split("_")
            if len(parts) < 3:
                logger.warning("Skipping unrecognized file name: %s", raw_path.name)
                continue
            year, term = parts[1], parts[2]
            semester_label = f"{year}-{term}"
            staged_path = cache_manager.staged_file(year, term)

            # Stage 1: produce / load normalized JSON.
            if not staged_path.exists() or reparse:
                self.stdout.write(
                    f"Parsing raw XLS into JSON: {staged_path.name}"
                )
                records = scraper.parse_raw(raw_path, semester_label)
                cache_manager.save_staged(year, term, records)
            else:
                self.stdout.write(f"Loading staged JSON: {staged_path.name}")
                records = cache_manager.load_staged(year, term)

            # Stage 2: import into DB.
            self.stdout.write(f"Importing {semester_label} into DB...")
            stats = self._import_semester(
                school_id=school_id,
                year=int(year),
                term=int(term),
                records=records,
                converter=converter,
            )
            self.stdout.write(self.style.SUCCESS(
                f"{semester_label} 匯入完成: "
                f"{stats['imported']} offerings, "
                f"{stats['timeslots']} timeslots, "
                f"{stats['skipped_slots']} timeslots skipped."
            ))

    @transaction.atomic
    def _import_semester(
        self,
        *,
        school_id: str,
        year: int,
        term: int,
        records: list[dict],
        converter: TimeConverter,
    ) -> dict[str, int]:
        imported = 0
        timeslot_count = 0
        skipped_slots = 0

        for item in records:
            add_rule = item.get("add_rule", "")
            prereq_codes = _parse_prereq_codes(add_rule)
            campus_val = item.get("campus", "")
            teacher_record = _get_or_create_teacher(
                item.get("teacher_name", ""), school_id,
            )

            # Resolve wall-clock for every timeslot up front so the
            # CourseRecord JSON and the CourseOfferingTimeSlot rows
            # share one source of truth. Slots whose period code is
            # unknown for this campus, or whose code does not have a
            # canonical 1..15 integer (e.g. NTNU's "0" early-bird
            # hour), are dropped from both writes.
            resolved_slots: list[
                tuple[int, str, int, dt_time, dt_time]
            ] = []
            for ts in item.get("timeslots", []):
                try:
                    start, end = converter.get_times(campus_val, ts["period"])
                except ValueError:
                    logger.warning(
                        "Skipping unknown timeslot for %s: campus=%r period=%r",
                        item["serial_number"], campus_val, ts.get("period"),
                    )
                    skipped_slots += 1
                    continue
                try:
                    period_int = converter.code_to_int(ts["period"])
                except ValueError:
                    logger.warning(
                        "Skipping non-canonical period for %s: period=%r",
                        item["serial_number"], ts.get("period"),
                    )
                    skipped_slots += 1
                    continue
                resolved_slots.append((ts["day"], ts["period"], period_int, start, end))

            CourseRecord.objects.update_or_create(
                school=school_id,
                code=item["course_code"],
                defaults={
                    "name": item["name"],
                    "credits": item["credits"],
                    "category": item["category"],
                    "prereq_codes": prereq_codes,
                    "teacher": teacher_record,
                    "classroom": item.get("classroom", ""),
                    "capacity": item.get("capacity", 0),
                    "add_rule": add_rule,
                    "english_name": item.get("english_name", ""),
                    "description": item.get("description", ""),
                    "timeslots": [
                        {
                            "day": day,
                            "period": period_int,
                            "period_code": period_code,
                            "school": school_id,
                            "start_time": start.strftime("%H:%M"),
                            "end_time": end.strftime("%H:%M"),
                        }
                        for (day, period_code, period_int, start, end)
                        in resolved_slots
                    ],
                },
            )

            offering, _ = CourseOffering.objects.update_or_create(
                school=school_id,
                year=year,
                term=term,
                serial_number=item["serial_number"],
                defaults={
                    "course_code": item["course_code"],
                    "name": item["name"],
                    "department": item.get("department", ""),
                    "credits": item["credits"],
                    "teacher_name": item.get("teacher_name", ""),
                    "category": item["category"],
                    "classroom": item.get("classroom", ""),
                    "campus": campus_val,
                    "capacity": item.get("capacity", 0),
                    "add_rule": add_rule,
                    "description": item.get("description", ""),
                    "english_name": item.get("english_name", ""),
                },
            )

            # Replace timeslots wholesale; bulk_create is one INSERT per
            # offering instead of N.
            offering.timeslots.all().delete()
            new_slots = [
                CourseOfferingTimeSlot(
                    offering=offering,
                    day=day,
                    period_code=period_code,
                    start_time=start,
                    end_time=end,
                )
                for (day, period_code, _period_int, start, end) in resolved_slots
            ]
            if new_slots:
                CourseOfferingTimeSlot.objects.bulk_create(new_slots)
                timeslot_count += len(new_slots)

            imported += 1

        return {
            "imported": imported,
            "timeslots": timeslot_count,
            "skipped_slots": skipped_slots,
        }
