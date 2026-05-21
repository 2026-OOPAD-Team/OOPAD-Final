"""Load the bundled NTNU 113-1 catalog fixture into the local DB.

The fixture file lives at ``apps/core/fixtures/ntnu_113_1.json.gz`` and
contains the same five tables that ``import_data`` writes when the
scraper runs locally:

    core.SchoolPeriodSchedule
    core.TeacherRecord
    core.CourseRecord
    core.CourseOffering
    core.CourseOfferingTimeSlot

Total ~14 000 rows compressed to ~830 KB. The fixture is checked in so
the Railway production DB can match the local one without re-running
the (Playwright-driven, prod-disabled) scraper.

Idempotency: Django's ``loaddata`` uses primary keys from the fixture,
so re-running this command after the rows already exist updates them
in place — safe to chain alongside ``seed_data`` in the
``preDeployCommand`` if we ever want zero-touch refresh.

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
    help = "Load the bundled NTNU 113-1 catalog fixture into the current DB."

    DEFAULT_FIXTURE = (
        Path(__file__).resolve().parents[2] / "fixtures" / "ntnu_113_1.json.gz"
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--fixture",
            default=str(self.DEFAULT_FIXTURE),
            help=(
                "Path to the gzipped Django fixture file. "
                "Defaults to the bundled apps/core/fixtures/ntnu_113_1.json.gz."
            ),
        )

    def handle(self, *args, **options) -> None:
        src = Path(options["fixture"])
        if not src.exists():
            self.stderr.write(self.style.ERROR(
                f"Fixture not found: {src}",
            ))
            return

        # Django's loaddata wants a *path*, not a stream, so decompress
        # into a temp file. Cleanup happens via the context manager.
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
                "NTNU 113-1 catalog fixture loaded.",
            ))
        finally:
            tmp_path.unlink(missing_ok=True)
