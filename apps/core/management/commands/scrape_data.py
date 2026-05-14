"""Fetch raw course data for one or more semesters from a school's site.

This is a thin wrapper around `tools.scrapers.get_scraper(school_id)` so
that adding a new school only requires registering a new scraper in
`tools/scrapers/__init__.py`.
"""
from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from tools.scrapers import get_scraper, supported_schools
from tools.scrapers.cache_manager import CacheManager


class Command(BaseCommand):
    help = "Run the scraper for a specific school to fetch and stage course data."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--school",
            type=str,
            default="ntnu",
            help=f"Target school_id. Supported: {supported_schools()}",
        )
        parser.add_argument(
            "--year", type=str, nargs="+", required=True, help="Academic year(s)"
        )
        parser.add_argument(
            "--term", type=str, nargs="+", required=True, help="Semester(s)"
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="強制重新下載，即使快取已存在",
        )

    def handle(self, *args, **options) -> None:
        school_id: str = options["school"]
        years: list[str] = options["year"]
        terms: list[str] = options["term"]
        force: bool = options["force"]

        try:
            scraper = get_scraper(school_id)
        except ValueError as e:
            raise CommandError(str(e)) from e

        cache_manager = CacheManager(school_id=school_id)

        for year in years:
            for term in terms:
                raw_path = cache_manager.raw_file(year, term, ext="xls")
                if raw_path.exists() and not force:
                    self.stdout.write(self.style.NOTICE(
                        f"{year}-{term} 已存在原始資料，跳過下載 "
                        "(使用 --force 強制更新)。"
                    ))
                    continue

                self.stdout.write(self.style.SUCCESS(
                    f"啟動 {school_id} 爬蟲，學期: {year}-{term}..."
                ))
                result = scraper.run(year, term)

                if result.success:
                    self.stdout.write(self.style.SUCCESS(
                        f"{year}-{term} 爬取成功，共 {len(result.data)} 筆。"
                    ))
                else:
                    self.stdout.write(self.style.ERROR(
                        f"{year}-{term} 爬取失敗: {result.error_message}"
                    ))
