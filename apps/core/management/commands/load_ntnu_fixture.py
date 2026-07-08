"""Load the bundled NTNU catalog fixture into the local DB.

The fixture file lives at ``apps/core/fixtures/ntnu_catalog.json.gz``
and contains the same five tables ``import_data`` writes when the
scraper runs locally:

    core.SchoolPeriodSchedule
    core.TeacherRecord
    core.CourseRecord
    core.CourseOffering
    core.CourseOfferingTimeSlot

Coverage: NTNU 111-1 through 114-3 — 12 (year, term) combinations
covering Fall / Spring / Summer for academic years 111 to 114
(108-119 in Gregorian terms, 2022-2026). Total ≈ 168 000 rows
compressed to ≈ 4.7 MB. The fixture is checked in so the Railway
production DB can match the local one without re-running the
(Playwright-driven, prod-disabled) scraper.

The fixture is dumped from a fresh ``migrate`` + ``import_data`` DB
with NO ``seed_data`` overlay, so it contains zero demo
TeacherRecord rows (no ``lin@ntnu.edu.tw`` etc.). That avoids the
``core_teacherrecord_email_key`` unique-violation that the prior
single-term fixture hit when load_ntnu_fixture ran after seed_data
had already created the same demo rows.

Idempotency: Django's ``loaddata`` uses primary keys from the
fixture, so re-running this command after the rows already exist
updates them in place — safe to chain in ``preDeployCommand``.

Run locally (against the dev Postgres):

    uv run python manage.py load_ntnu_fixture

Or on Railway via the dashboard shell:

    uv run python manage.py load_ntnu_fixture
"""
from __future__ import annotations

import gzip
import shutil
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Load the bundled NTNU catalog fixture into the current DB."

    DEFAULT_FIXTURE = (
        Path(__file__).resolve().parents[2] / "fixtures" / "ntnu_catalog.json.gz"
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--fixture",
            default=str(self.DEFAULT_FIXTURE),
            help=(
                "Path to the gzipped Django fixture file. "
                "Defaults to the bundled apps/core/fixtures/ntnu_catalog.json.gz."
            ),
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help=(
                "Reload the fixture even when the catalog is already "
                "populated. Without this, a non-empty CourseRecord table "
                "is left untouched so a redeploy never reverts edits made "
                "through the app (teacher timeslots/capacity/name/etc.)."
            ),
        )

    def handle(self, *args, **options) -> None:
        # Deploy safety (F03): the Railway preDeployCommand runs this on
        # every push. loaddata upserts by primary key, so re-running it
        # would revert any CourseRecord a teacher edited back to the
        # bundled snapshot. Skip when the catalog already exists; only an
        # explicit --force reloads. A first deploy has an empty table and
        # still initialises fully.
        from apps.core.models import CourseRecord

        if not options.get("force") and CourseRecord.objects.exists():
            self.stdout.write(
                "Catalog already populated "
                f"({CourseRecord.objects.count()} courses); skipping fixture "
                "load. Pass --force to reload from the bundled snapshot."
            )
            return

        src = Path(options["fixture"])
        if not src.exists():
            self.stderr.write(self.style.ERROR(
                f"Fixture not found: {src}",
            ))
            return

        # Django's loaddata wants a *path*, not a stream, so decompress
        # into a temp file. Cleanup happens via the finally block.
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="wb",
        ) as tmp:
            with gzip.open(src, "rb") as gz:
                shutil.copyfileobj(gz, tmp)
            tmp_path = Path(tmp.name)

        try:
            size = src.stat().st_size
            self.stdout.write(
                f"Loading fixture from {src.name} ({size} bytes gzipped)…",
            )
            call_command("loaddata", str(tmp_path), verbosity=options.get("verbosity", 1))
            self.stdout.write(self.style.SUCCESS(
                "NTNU catalog fixture loaded (111-1 through 114-3).",
            ))
        finally:
            tmp_path.unlink(missing_ok=True)
