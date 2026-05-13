from django.core.management.base import BaseCommand

from tools.scrapers.ntnu import NTNUScraper


class Command(BaseCommand):
    help = "Run the scraper for a specific school to fetch and stage course data."

    def add_arguments(self, parser):
        parser.add_argument(
            "--school", type=str, default="ntnu", help="Target school ID (e.g., ntnu)"
        )
        parser.add_argument("--year", type=str, nargs="+", required=True, help="Academic year(s)")
        parser.add_argument("--term", type=str, nargs="+", required=True, help="Semester(s)")
        parser.add_argument("--force", action="store_true", help="強制重新下載，即使已有快取")

    def handle(self, *args, **options):
        school_id = options["school"]
        years = options["year"]
        terms = options["term"]
        force = options["force"]

        if school_id == "ntnu":
            scraper = NTNUScraper()
        else:
            self.stdout.write(self.style.ERROR(f"不支援的學校代碼: {school_id}"))
            return

        from pathlib import Path
        raw_dir = Path("cache/raw")

        for year in years:
            for term in terms:
                raw_path = raw_dir / f"{school_id}_{year}_{term}.xls"

                if raw_path.exists() and not force:
                    self.stdout.write(
                        self.style.NOTICE(
                            f"⏩ {year}-{term} 已存在原始資料，跳過下載 (使用 --force 強制更新)。"
                        )
                    )
                    continue

                self.stdout.write(
                    self.style.SUCCESS(f"正在啟動 {school_id} 爬蟲，學期: {year}-{term}...")
                )
                result = scraper.run(year, term)


                if result.success:
                    self.stdout.write(
                        self.style.SUCCESS(f"✅ {year}-{term} 爬取成功！已存入快取。")
                    )
                else:
                    self.stdout.write(
                        self.style.ERROR(f"❌ {year}-{term} 爬取失敗: {result.error_message}")
                    )

