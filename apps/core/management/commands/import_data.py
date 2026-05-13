import json
import re
from datetime import time as dt_time
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.core.models import (
    CourseOffering,
    CourseOfferingTimeSlot,
    CourseRecord,
    SchoolPeriodSchedule,
)
from tools.scrapers.cache_manager import CacheManager
from tools.scrapers.ntnu import NTNUScraper


class TimeConverter:
    """進階防禦性設計：支援同校不同校區的節次轉換。"""

    def __init__(self, school: str):
        self.school = school
        self.cache = {} # Key: (campus, period_code)

        # 載入該校所有校區的節次定義
        schedules = SchoolPeriodSchedule.objects.filter(school=school)
        for s in schedules:
            self.cache[(s.campus, s.period_code)] = (s.start_time, s.end_time)

        if not self.cache:
            raise RuntimeError(f"錯誤：資料庫中找不到學校 '{school}' 的任何節次定義。")

    def get_times(self, campus: str, period_code: str) -> tuple[dt_time, dt_time]:
        # 優先找特定校區，找不到則找預設 (campus="")
        key = (campus, period_code)
        if key in self.cache:
            return self.cache[key]

        default_key = ("", period_code)
        if default_key in self.cache:
            return self.cache[default_key]

        raise ValueError(
            f"錯誤：學校 '{self.school}' 的校區 '{campus}' 未定義節次 '{period_code}'。"
        )


class Command(BaseCommand):
    help = "將爬蟲原始資料匯入資料庫 (支援 XLS -> JSON -> DB 流程與擋修解析)。"

    def add_arguments(self, parser):
        parser.add_argument("--school", type=str, default="ntnu")
        parser.add_argument(
            "--reparse", action="store_true", help="強制重新從 raw XLS 解析並產生 JSON"
        )

    def handle(self, *args, **options):
        school_id = options["school"]
        converter = TimeConverter(school_id)
        cache_manager = CacheManager()

        xls_dir = Path("cache/scraped/ntnu/xls")
        xls_files = list(xls_dir.glob(f"{school_id}_*.xls"))

        if not xls_files:
            self.stdout.write(self.style.WARNING(f"找不到 {school_id} 的原始 XLS 檔案。"))
            return

        scraper = NTNUScraper()

        for xls_path in xls_files:
            parts = xls_path.stem.split("_")
            if len(parts) < 3:
                continue
            year = parts[1]
            term = parts[2]
            semester_label = f"{year}-{term}"

            json_path = cache_manager.json_path / f"{school_id}_{year}_{term}.json"

            # 第一階段：XLS -> JSON (如果 JSON 不存在或強制重新解析)
            if not json_path.exists() or options.get("reparse"):
                self.stdout.write(f"正在從 XLS 解析並產生 JSON: {json_path.name}")
                records = scraper._parse_xls(xls_path, semester_label)
                cache_manager.save_staged(school_id, year, term, records)
            else:
                self.stdout.write(f"正在從現有 JSON 讀取資料: {json_path.name}")
                with open(json_path, encoding="utf-8") as f:
                    records = json.load(f)

            # 第二階段：JSON -> DB (含擋修解析)
            self.stdout.write(f"正在將 {semester_label} 資料匯入資料庫...")

            success_count = 0
            with transaction.atomic():
                for item in records:
                    # 解析擋修 (Prerequisites)
                    add_rule = item.get("add_rule", "")
                    prereq_codes = re.findall(r'【([A-Z0-9]+)\s+[^】]+】', add_rule)

                    # 同步更新 CourseRecord (核心目錄)
                    CourseRecord.objects.update_or_create(
                        code=item["course_code"],
                        defaults={
                            "name": item["name"],
                            "credits": item["credits"],
                            "category": item["category"],
                            "prereq_codes": prereq_codes, # 這裡就是自動解析的結果！
                        }
                    )

                    campus_val = item.get("campus", "")
                    offering, created = CourseOffering.objects.update_or_create(
                        school=school_id,
                        year=int(year),
                        term=int(term),
                        serial_number=item["serial_number"],
                        defaults={
                            "course_code": item["course_code"],
                            "name": item["name"],
                            "department": item.get("department", ""),
                            "credits": item["credits"],
                            "teacher_name": item["teacher_name"],
                            "category": item["category"],
                            "classroom": item["classroom"],
                            "campus": campus_val,
                            "capacity": item["capacity"],
                            "add_rule": add_rule,
                            "description": item.get("description", ""),
                            "english_name": item.get("english_name", ""),
                        }
                    )

                    offering.timeslots.all().delete()

                    for ts in item.get("timeslots", []):
                        try:
                            start, end = converter.get_times(campus_val, ts["period"])
                            CourseOfferingTimeSlot.objects.create(
                                offering=offering,
                                day=ts["day"],
                                period_code=ts["period"],
                                start_time=start,
                                end_time=end
                            )
                        except ValueError:
                            # 靜默忽略常見的非標準節次
                            pass

                    success_count += 1

            self.stdout.write(
                self.style.SUCCESS(f"✅ {semester_label} 匯入與擋修解析完成：{success_count} 筆。")
            )
