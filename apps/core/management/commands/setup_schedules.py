"""Seed the SchoolPeriodSchedule table with per-campus period-to-time data.

Currently the only school with schedule data is NTNU. Adding another
school means defining its periods in a new dictionary below and
listing it under the `--school` choices.
"""
from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.core.models import SchoolPeriodSchedule

# NTNU 校本部 / 公館校區 (相同節次時間)
_NTNU_MAIN_PERIODS: list[tuple[str, str, str]] = [
    ("0", "07:10", "08:00"), ("1", "08:10", "09:00"), ("2", "09:10", "10:00"),
    ("3", "10:20", "11:10"), ("4", "11:20", "12:10"), ("5", "12:20", "13:10"),
    ("6", "13:20", "14:10"), ("7", "14:20", "15:10"), ("8", "15:30", "16:20"),
    ("9", "16:30", "17:20"), ("10", "17:30", "18:20"), ("A", "18:40", "19:30"),
    ("B", "19:35", "20:25"), ("C", "20:30", "21:20"), ("D", "21:25", "22:15"),
]

# NTNU 林口校區 (獨立節次時間)
_NTNU_LINKOU_PERIODS: list[tuple[str, str, str]] = [
    ("1", "08:00", "08:50"), ("2", "09:00", "09:50"), ("3", "10:00", "10:50"),
    ("4", "11:00", "11:50"), ("5", "12:30", "13:20"), ("6", "13:30", "14:20"),
    ("7", "14:25", "15:15"), ("8", "15:20", "16:10"), ("9", "16:15", "17:05"),
]

# campus name "" is treated by TimeConverter as the default when a specific
# campus has no entry, so we record main-campus periods under "" as well.
_NTNU_CAMPUSES_FOR_MAIN: tuple[str, ...] = ("", "校本部", "公館校區")

SUPPORTED_SCHOOLS = ("ntnu",)


class Command(BaseCommand):
    help = "初始化校區節次對照表。目前支援: " + ", ".join(SUPPORTED_SCHOOLS)

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--school",
            type=str,
            default="ntnu",
            choices=SUPPORTED_SCHOOLS,
            help="Target school_id",
        )

    def handle(self, *args, **options) -> None:
        school_id = options["school"]
        if school_id != "ntnu":
            # Defensive: argparse 'choices' should already block this.
            raise CommandError(f"Unsupported school_id: {school_id!r}")

        count = self._seed_ntnu()
        self.stdout.write(
            self.style.SUCCESS(
                f"成功初始化 {school_id} 共 {count} 筆節次定義。"
            )
        )

    def _seed_ntnu(self) -> int:
        count = 0
        for code, start, end in _NTNU_MAIN_PERIODS:
            for campus in _NTNU_CAMPUSES_FOR_MAIN:
                SchoolPeriodSchedule.objects.update_or_create(
                    school="ntnu", campus=campus, period_code=code,
                    defaults={"start_time": start, "end_time": end},
                )
                count += 1

        for code, start, end in _NTNU_LINKOU_PERIODS:
            SchoolPeriodSchedule.objects.update_or_create(
                school="ntnu", campus="林口校區", period_code=code,
                defaults={"start_time": start, "end_time": end},
            )
            count += 1

        return count
