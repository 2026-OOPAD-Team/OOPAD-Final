from django.core.management.base import BaseCommand

from apps.core.models import SchoolPeriodSchedule


class Command(BaseCommand):
    help = "初始化雙校區節次對照表"

    def handle(self, *args, **options):
        # 1. 師大校本部 / 公館校區 (相同課表)
        ntnu_main_periods = [
            ("0", "07:10", "08:00"), ("1", "08:10", "09:00"), ("2", "09:10", "10:00"),
            ("3", "10:20", "11:10"), ("4", "11:20", "12:10"), ("5", "12:20", "13:10"),
            ("6", "13:20", "14:10"), ("7", "14:20", "15:10"), ("8", "15:30", "16:20"),
            ("9", "16:30", "17:20"), ("10", "17:30", "18:20"), ("A", "18:40", "19:30"),
            ("B", "19:35", "20:25"), ("C", "20:30", "21:20"), ("D", "21:25", "22:15"),
        ]

        # 2. 師大林口校區 (獨立課表)
        ntnu_linkou_periods = [
            ("1", "08:00", "08:50"), ("2", "09:00", "09:50"), ("3", "10:00", "10:50"),
            ("4", "11:00", "11:50"), ("5", "12:30", "13:20"), ("6", "13:30", "14:20"),
            ("7", "14:25", "15:15"), ("8", "15:20", "16:10"), ("9", "16:15", "17:05"),
        ]

        count = 0

        # 錄入校本部 (campus="" 代表預設或本部)
        for code, start, end in ntnu_main_periods:
            for c_name in ["", "校本部", "公館校區"]:
                SchoolPeriodSchedule.objects.update_or_create(
                    school="ntnu", campus=c_name, period_code=code,
                    defaults={"start_time": start, "end_time": end}
                )
                count += 1

        # 錄入林口校區
        for code, start, end in ntnu_linkou_periods:
            SchoolPeriodSchedule.objects.update_or_create(
                school="ntnu", campus="林口校區", period_code=code,
                defaults={"start_time": start, "end_time": end}
            )
            count += 1

        self.stdout.write(self.style.SUCCESS(f"成功初始化師大雙校區共 {count} 筆節次定義。"))
