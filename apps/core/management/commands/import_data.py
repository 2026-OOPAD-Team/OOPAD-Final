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


class TimeConverter:
    """Maps (campus, period_code) -> (start_time, end_time) for a school."""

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

            CourseRecord.objects.update_or_create(
                code=item["course_code"],
                defaults={
                    "name": item["name"],
                    "credits": item["credits"],
                    "category": item["category"],
                    "prereq_codes": prereq_codes,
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
            new_slots: list[CourseOfferingTimeSlot] = []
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
                new_slots.append(CourseOfferingTimeSlot(
                    offering=offering,
                    day=ts["day"],
                    period_code=ts["period"],
                    start_time=start,
                    end_time=end,
                ))
            if new_slots:
                CourseOfferingTimeSlot.objects.bulk_create(new_slots)
                timeslot_count += len(new_slots)

            imported += 1

        return {
            "imported": imported,
            "timeslots": timeslot_count,
            "skipped_slots": skipped_slots,
        }
