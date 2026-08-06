"""Additively import ONE (school, year, term) of offerings.

This is the only catalog write path that is safe to run against a
populated production database, and the one the term-rollover runbook
calls (see ``docs/deployment.md``). It exists because neither of the
two older paths can be pointed at production:

``import_data``
    ``update_or_create``s every ``CourseRecord`` in the export, so it
    overwrites the name / capacity / classroom / timeslots a teacher
    edited through the app for every course code the new term happens
    to contain. That is the regression F03 was written to prevent.

``load_ntnu_fixture``
    ``loaddata`` upserts by primary key. It refuses to run on a
    non-empty catalog for exactly that reason, and its ``--force``
    reverts the whole catalog to the bundled snapshot.

What this command does instead:

- ``CourseOffering`` and ``CourseOfferingTimeSlot`` for the target term
  are upserted freely. They are per-term records that no user edits,
  keyed on ``school + year + term + serial_number``. Re-running
  converges: a row whose fields already match is not re-saved, so
  ``updated_at`` does not churn across redeploys.
- ``CourseRecord`` is CREATED for a course code the catalog has never
  seen and is **NEVER** updated when the row already exists. That
  invariant is the entire point of this command; ``get_or_create`` is
  load-bearing, not a stylistic choice, and
  ``tests/apps/core/test_import_term_offerings.py`` pins it.

When one term lists the same course code under several serial numbers
(115-1: 3243 offerings, 2372 distinct codes) the first record in file
order creates the catalog row and the rest leave it alone, so the
outcome is deterministic for a given payload.

Input is a JSON list in the same shape the scraper stages under
``cache/<school>/staged/<school>_<year>_<term>.json``, read from a
gzipped copy committed under ``data/``. The scraper is Playwright
driven and cannot run on the Railway host, so the payload has to travel
with the repo; nothing here touches the network.

Usage::

    uv run python manage.py import_term_offerings \\
        --school ntnu --year 115 --term 1 --dry-run
    uv run python manage.py import_term_offerings \\
        --school ntnu --year 115 --term 1
"""
from __future__ import annotations

import gzip
import json
import logging
from collections import Counter
from datetime import time as dt_time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from apps.core.management.commands.import_data import (
    TimeConverter,
    _get_or_create_teacher,
    _parse_prereq_codes,
)
from apps.core.models import (
    CourseOffering,
    CourseOfferingTimeSlot,
    CourseRecord,
    TeacherRecord,
)

logger = logging.getLogger(__name__)

DATA_DIR = Path(settings.BASE_DIR) / "data"

# A record without these cannot key an offering or fill the non-null
# CourseRecord columns; it is skipped and reported rather than crashing
# the whole term.
_REQUIRED_FIELDS = ("serial_number", "course_code", "name", "credits", "category")

# CourseOffering columns this importer owns. Everything else on the
# model is either a key or an auto timestamp.
_OFFERING_FIELDS = (
    "course_code",
    "name",
    "department",
    "credits",
    "teacher_name",
    "category",
    "classroom",
    "campus",
    "capacity",
    "add_rule",
    "description",
    "english_name",
)

_SUMMARY_ROWS = (
    ("offerings created", "offerings_created"),
    ("offerings updated", "offerings_updated"),
    ("offerings unchanged", "offerings_unchanged"),
    ("course records created", "records_created"),
    ("course records untouched", "records_untouched"),
    ("teachers created", "teachers_created"),
    ("timeslots written", "timeslots_written"),
    ("timeslot sets unchanged", "timeslots_unchanged"),
)

_LABEL_WIDTH = 25


class _DryRunRollbackError(Exception):
    """Internal signal that unwinds the transaction after a dry run."""

    def __init__(self, stats: dict) -> None:
        super().__init__("dry run")
        self.stats = stats


def default_data_file(school: str, year: int, term: int) -> Path:
    """Path of the committed payload for one term."""
    return DATA_DIR / f"offerings_{school}_{year}_{term}.json.gz"


def load_records(path: Path) -> list[dict]:
    """Read a staged-shape JSON list, gzipped (``.gz``) or plain."""
    try:
        if path.suffix == ".gz":
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                data = json.load(handle)
        else:
            data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.error("Unreadable term offering payload %s: %s", path, exc)
        raise CommandError(f"無法讀取開課資料檔 {path}: {exc}") from exc
    if not isinstance(data, list):
        raise CommandError(
            f"開課資料檔 {path} 格式錯誤: 期望 JSON list，實際為 {type(data).__name__}。"
        )
    return data


def _missing_fields(item: dict) -> list[str]:
    missing: list[str] = []
    for field in _REQUIRED_FIELDS:
        value = item.get(field)
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(field)
    return missing


class Command(BaseCommand):
    help = (
        "Additively import one term's offerings from a committed data file. "
        "Existing CourseRecord rows are never modified."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--school", default="ntnu", help="Target school_id.")
        parser.add_argument(
            "--year", type=int, required=True, help="ROC academic year, e.g. 115",
        )
        parser.add_argument(
            "--term", type=int, required=True, help="Term within the year, e.g. 1",
        )
        parser.add_argument(
            "--file",
            default="",
            help=(
                "Payload path. Defaults to "
                "data/offerings_<school>_<year>_<term>.json.gz."
            ),
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help=(
                "Report what would be created / updated and write nothing. "
                "Runs the real import inside a transaction that is rolled "
                "back, so the numbers are the ones the real run produces."
            ),
        )

    def handle(self, *args, **options) -> None:
        school: str = options["school"]
        year: int = options["year"]
        term: int = options["term"]
        dry_run: bool = options["dry_run"]

        path = (
            Path(options["file"])
            if options["file"]
            else default_data_file(school, year, term)
        )
        if not path.exists():
            logger.error("Term offering payload not found: %s", path)
            raise CommandError(
                f"找不到開課資料檔 {path}。"
                "請確認該學期的資料檔已隨 repo 一起部署，或以 --file 指定路徑。"
            )

        # Raises CommandError naming setup_schedules when the period
        # table is empty, and gives us import_data's period_code -> int
        # mapping so both importers emit the same TimeSlot integers.
        converter = TimeConverter(school)
        records = load_records(path)

        self.stdout.write(
            f"{school} {year}-{term}: {len(records)} records from {path.name}"
        )

        if dry_run:
            try:
                with transaction.atomic():
                    stats = self._import_term(
                        school=school, year=year, term=term,
                        records=records, converter=converter,
                    )
                    raise _DryRunRollbackError(stats)
            except _DryRunRollbackError as signal:
                stats = signal.stats
        else:
            with transaction.atomic():
                stats = self._import_term(
                    school=school, year=year, term=term,
                    records=records, converter=converter,
                )

        self._report(stats, school=school, year=year, term=term, dry_run=dry_run)

    # ------------------------------------------------------------------

    def _import_term(
        self,
        *,
        school: str,
        year: int,
        term: int,
        records: list[dict],
        converter: TimeConverter,
    ) -> dict:
        stats: dict = {key: 0 for _label, key in _SUMMARY_ROWS}
        stats["skipped_records"] = 0
        stats["skipped_slots"] = 0
        record_reasons: Counter[str] = Counter()
        slot_reasons: Counter[str] = Counter()
        teachers_before = TeacherRecord.objects.filter(school=school).count()

        for item in records:
            missing = _missing_fields(item)
            if missing:
                reason = f"missing {','.join(missing)}"
                logger.warning(
                    "Skipping %s %s-%s record %r: %s",
                    school, year, term, item.get("serial_number", "?"), reason,
                )
                record_reasons[reason] += 1
                stats["skipped_records"] += 1
                continue
            try:
                credits = int(item["credits"])
                capacity = int(item.get("capacity") or 0)
            except (TypeError, ValueError):
                reason = "non-numeric credits/capacity"
                logger.warning(
                    "Skipping %s %s-%s record %r: %s",
                    school, year, term, item["serial_number"], reason,
                )
                record_reasons[reason] += 1
                stats["skipped_records"] += 1
                continue

            add_rule = item.get("add_rule", "")
            campus = item.get("campus", "")
            teacher = _get_or_create_teacher(item.get("teacher_name", ""), school)
            resolved_slots = self._resolve_slots(
                item, campus=campus, converter=converter,
                stats=stats, reasons=slot_reasons,
            )

            # INVARIANT (F03): get_or_create, never update_or_create.
            # A CourseRecord that already exists carries whatever the
            # teacher edited through the app; this importer adds a
            # term's offerings and must leave the catalog row alone.
            _record, created = CourseRecord.objects.get_or_create(
                school=school,
                code=item["course_code"],
                defaults={
                    "name": item["name"],
                    "credits": credits,
                    "category": item["category"],
                    "prereq_codes": _parse_prereq_codes(add_rule),
                    "teacher": teacher,
                    "classroom": item.get("classroom", ""),
                    "capacity": capacity,
                    "add_rule": add_rule,
                    "english_name": item.get("english_name", ""),
                    "description": item.get("description", ""),
                    "timeslots": [
                        {
                            "day": day,
                            "period": period_int,
                            "period_code": period_code,
                            "school": school,
                            "start_time": start.strftime("%H:%M"),
                            "end_time": end.strftime("%H:%M"),
                        }
                        for (day, period_code, period_int, start, end)
                        in resolved_slots
                    ],
                },
            )
            stats["records_created" if created else "records_untouched"] += 1

            offering = self._upsert_offering(
                school=school, year=year, term=term, item=item,
                credits=credits, capacity=capacity, campus=campus,
                add_rule=add_rule, stats=stats,
            )
            self._sync_timeslots(offering, resolved_slots, stats=stats)

        stats["teachers_created"] = (
            TeacherRecord.objects.filter(school=school).count() - teachers_before
        )
        stats["record_reasons"] = record_reasons
        stats["slot_reasons"] = slot_reasons
        return stats

    def _resolve_slots(
        self,
        item: dict,
        *,
        campus: str,
        converter: TimeConverter,
        stats: dict,
        reasons: Counter,
    ) -> list[tuple[int, str, int, dt_time, dt_time]]:
        """Resolve wall-clock for each timeslot, mirroring import_data.

        Both the CourseRecord JSON and the CourseOfferingTimeSlot rows
        read from this one list, so they cannot disagree. Slots whose
        period code is unknown for the campus, or which have no
        canonical 1..15 integer (NTNU's "0" early-bird hour), are
        dropped from both and counted with their reason.
        """
        resolved: list[tuple[int, str, int, dt_time, dt_time]] = []
        for slot in item.get("timeslots", []):
            period_code = slot.get("period")
            try:
                start, end = converter.get_times(campus, period_code)
            except ValueError:
                logger.warning(
                    "Skipping unknown timeslot for %s: campus=%r period=%r",
                    item["serial_number"], campus, period_code,
                )
                reasons["unknown period code"] += 1
                stats["skipped_slots"] += 1
                continue
            try:
                period_int = converter.code_to_int(period_code)
            except ValueError:
                logger.warning(
                    "Skipping non-canonical period for %s: period=%r",
                    item["serial_number"], period_code,
                )
                reasons["non-canonical period"] += 1
                stats["skipped_slots"] += 1
                continue
            resolved.append((slot["day"], period_code, period_int, start, end))
        return resolved

    def _upsert_offering(
        self,
        *,
        school: str,
        year: int,
        term: int,
        item: dict,
        credits: int,
        capacity: int,
        campus: str,
        add_rule: str,
        stats: dict,
    ) -> CourseOffering:
        """Create or update the term's offering row.

        Unlike a plain ``update_or_create`` this compares first and
        saves only on a real difference, so a re-run of an unchanged
        term is a no-op instead of touching ``updated_at`` on every row.
        """
        values = {
            "course_code": item["course_code"],
            "name": item["name"],
            "department": item.get("department", ""),
            "credits": credits,
            "teacher_name": item.get("teacher_name", ""),
            "category": item["category"],
            "classroom": item.get("classroom", ""),
            "campus": campus,
            "capacity": capacity,
            "add_rule": add_rule,
            "description": item.get("description", ""),
            "english_name": item.get("english_name", ""),
        }
        keys = {
            "school": school,
            "year": year,
            "term": term,
            "serial_number": item["serial_number"],
        }
        offering = CourseOffering.objects.filter(**keys).first()
        if offering is None:
            stats["offerings_created"] += 1
            return CourseOffering.objects.create(**keys, **values)

        if any(getattr(offering, field) != values[field] for field in _OFFERING_FIELDS):
            for field in _OFFERING_FIELDS:
                setattr(offering, field, values[field])
            offering.save()
            stats["offerings_updated"] += 1
        else:
            stats["offerings_unchanged"] += 1
        return offering

    def _sync_timeslots(
        self,
        offering: CourseOffering,
        resolved_slots: list[tuple[int, str, int, dt_time, dt_time]],
        *,
        stats: dict,
    ) -> None:
        desired = sorted(
            (day, period_code, start, end)
            for (day, period_code, _period_int, start, end) in resolved_slots
        )
        existing = sorted(
            (slot.day, slot.period_code, slot.start_time, slot.end_time)
            for slot in offering.timeslots.all()
        )
        if desired == existing:
            stats["timeslots_unchanged"] += 1
            return
        offering.timeslots.all().delete()
        if desired:
            CourseOfferingTimeSlot.objects.bulk_create([
                CourseOfferingTimeSlot(
                    offering=offering,
                    day=day,
                    period_code=period_code,
                    start_time=start,
                    end_time=end,
                )
                for (day, period_code, start, end) in desired
            ])
            stats["timeslots_written"] += len(desired)

    # ------------------------------------------------------------------

    def _report(
        self, stats: dict, *, school: str, year: int, term: int, dry_run: bool,
    ) -> None:
        header = (
            f"{school} {year}-{term} dry run (nothing written):"
            if dry_run
            else f"{school} {year}-{term} imported:"
        )
        self.stdout.write(header)
        for label, key in _SUMMARY_ROWS:
            self.stdout.write(f"  {label.ljust(_LABEL_WIDTH)}{stats[key]}")

        for label, count_key, reasons in (
            ("skipped records", "skipped_records", stats["record_reasons"]),
            ("skipped timeslots", "skipped_slots", stats["slot_reasons"]),
        ):
            count = stats[count_key]
            line = f"  {label.ljust(_LABEL_WIDTH)}{count}"
            if count:
                self.stdout.write(self.style.WARNING(line))
                for reason, times in sorted(reasons.items()):
                    self.stdout.write(self.style.WARNING(f"    {reason} ({times})"))
            else:
                self.stdout.write(line)

        if dry_run:
            self.stdout.write(
                "Nothing was written. Re-run without --dry-run to apply.",
            )
        else:
            self.stdout.write(self.style.SUCCESS(
                "Existing CourseRecord rows were left untouched.",
            ))
