"""Seed the local database with realistic NTNU CSIE sample data.

Idempotent — safe to re-run. Uses ``update_or_create`` so existing rows
are updated rather than duplicated.

Usage:
    python manage.py seed_data
    python manage.py seed_data --reset    # delete all seeded rows first
"""
from __future__ import annotations

from django.core.management.base import BaseCommand, CommandParser

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord

# 10 teachers — NTNU CSIE faculty + a few from MATH / GE.
TEACHERS: list[dict] = [
    {"name": "林軒田", "email": "lin@ntnu.edu.tw", "department": "CSIE", "title": "教授"},
    {"name": "陳怡君", "email": "chen@ntnu.edu.tw", "department": "CSIE", "title": "副教授"},
    {"name": "王建民", "email": "wang@ntnu.edu.tw", "department": "CSIE", "title": "教授"},
    {"name": "張育豪", "email": "zhang@ntnu.edu.tw", "department": "CSIE", "title": "助理教授"},
    {"name": "李美玲", "email": "lee@ntnu.edu.tw", "department": "CSIE", "title": "教授"},
    {"name": "黃志偉", "email": "huang@ntnu.edu.tw", "department": "CSIE", "title": "副教授"},
    {"name": "周文彬", "email": "chou@ntnu.edu.tw", "department": "MATH", "title": "教授"},
    {"name": "吳佩芬", "email": "wu@ntnu.edu.tw", "department": "MATH", "title": "副教授"},
    {"name": "蔡淑芬", "email": "tsai@ntnu.edu.tw", "department": "GE", "title": "教授"},
    {"name": "鄭明哲", "email": "cheng@ntnu.edu.tw", "department": "GE", "title": "副教授"},
]


# Courses — mix of required, electives, GE. Each row drives both
# CourseRecord fields and timeslot JSON.
# timeslots format: list of dicts with day (1-5), period (1-15).
COURSES: list[dict] = [
    # CSIE required
    {
        "code": "CSIE1010",
        "name": "計算機概論",
        "credits": 3,
        "category": "required",
        "teacher_email": "lin@ntnu.edu.tw",
        "prereqs": [],
        "slots": [{"day": 1, "period": 3}, {"day": 1, "period": 4}, {"day": 3, "period": 5}],
    },
    {
        "code": "CSIE1020",
        "name": "程式設計",
        "credits": 3,
        "category": "required",
        "teacher_email": "wang@ntnu.edu.tw",
        "prereqs": [],
        "slots": [{"day": 2, "period": 3}, {"day": 2, "period": 4}, {"day": 4, "period": 6}],
    },
    {
        "code": "CSIE2030",
        "name": "資料結構",
        "credits": 3,
        "category": "required",
        "teacher_email": "lin@ntnu.edu.tw",
        "prereqs": ["CSIE1020"],
        "slots": [{"day": 1, "period": 5}, {"day": 1, "period": 6}, {"day": 3, "period": 7}],
    },
    {
        "code": "CSIE2040",
        "name": "離散數學",
        "credits": 3,
        "category": "required",
        "teacher_email": "chou@ntnu.edu.tw",
        "prereqs": [],
        "slots": [{"day": 2, "period": 5}, {"day": 2, "period": 6}],
    },
    {
        "code": "CSIE2050",
        "name": "線性代數",
        "credits": 3,
        "category": "required",
        "teacher_email": "wu@ntnu.edu.tw",
        "prereqs": [],
        "slots": [{"day": 3, "period": 3}, {"day": 3, "period": 4}, {"day": 5, "period": 5}],
    },
    {
        "code": "CSIE3210",
        "name": "演算法概論",
        "credits": 3,
        "category": "required",
        "teacher_email": "chen@ntnu.edu.tw",
        "prereqs": ["CSIE2030"],
        "slots": [{"day": 1, "period": 7}, {"day": 1, "period": 8}, {"day": 3, "period": 9}],
    },
    {
        "code": "CSIE3220",
        "name": "作業系統",
        "credits": 3,
        "category": "required",
        "teacher_email": "huang@ntnu.edu.tw",
        "prereqs": ["CSIE2030"],
        "slots": [{"day": 2, "period": 7}, {"day": 2, "period": 8}, {"day": 4, "period": 9}],
    },
    {
        "code": "CSIE3230",
        "name": "計算機網路",
        "credits": 3,
        "category": "required",
        "teacher_email": "zhang@ntnu.edu.tw",
        "prereqs": ["CSIE2030"],
        "slots": [{"day": 4, "period": 5}, {"day": 4, "period": 6}, {"day": 4, "period": 7}],
    },
    # CSIE electives
    {
        "code": "CSIE4010",
        "name": "機器學習導論",
        "credits": 3,
        "category": "elective",
        "teacher_email": "lin@ntnu.edu.tw",
        "prereqs": ["CSIE3210", "CSIE2050"],
        "slots": [{"day": 5, "period": 6}, {"day": 5, "period": 7}, {"day": 5, "period": 8}],
    },
    {
        "code": "CSIE4020",
        "name": "深度學習",
        "credits": 3,
        "category": "elective",
        "teacher_email": "lin@ntnu.edu.tw",
        "prereqs": ["CSIE4010"],
        "slots": [{"day": 1, "period": 9}, {"day": 1, "period": 10}, {"day": 3, "period": 11}],
    },
    {
        "code": "CSIE4030",
        "name": "編譯器設計",
        "credits": 3,
        "category": "elective",
        "teacher_email": "huang@ntnu.edu.tw",
        "prereqs": ["CSIE3220"],
        "slots": [{"day": 2, "period": 9}, {"day": 2, "period": 10}],
    },
    {
        "code": "CSIE4040",
        "name": "資料庫系統",
        "credits": 3,
        "category": "elective",
        "teacher_email": "lee@ntnu.edu.tw",
        "prereqs": ["CSIE2030"],
        "slots": [{"day": 3, "period": 6}, {"day": 3, "period": 7}, {"day": 5, "period": 9}],
    },
    {
        "code": "CSIE4050",
        "name": "軟體工程",
        "credits": 3,
        "category": "elective",
        "teacher_email": "lee@ntnu.edu.tw",
        "prereqs": ["CSIE2030"],
        "slots": [{"day": 4, "period": 3}, {"day": 4, "period": 4}],
    },
    {
        "code": "CSIE4060",
        "name": "計算機圖學",
        "credits": 3,
        "category": "elective",
        "teacher_email": "zhang@ntnu.edu.tw",
        "prereqs": ["CSIE2030"],
        "slots": [{"day": 5, "period": 3}, {"day": 5, "period": 4}],
    },
    {
        "code": "CSIE4070",
        "name": "人工智慧",
        "credits": 3,
        "category": "elective",
        "teacher_email": "chen@ntnu.edu.tw",
        "prereqs": ["CSIE3210"],
        "slots": [{"day": 2, "period": 11}, {"day": 2, "period": 12}, {"day": 4, "period": 11}],
    },
    {
        "code": "CSIE4080",
        "name": "資訊安全",
        "credits": 3,
        "category": "elective",
        "teacher_email": "huang@ntnu.edu.tw",
        "prereqs": ["CSIE3230"],
        "slots": [{"day": 3, "period": 13}, {"day": 3, "period": 14}],
    },
    # MATH co-requisites
    {
        "code": "MATH2010",
        "name": "微積分",
        "credits": 4,
        "category": "required",
        "teacher_email": "wu@ntnu.edu.tw",
        "prereqs": [],
        "slots": [
            {"day": 1, "period": 1},
            {"day": 1, "period": 2},
            {"day": 3, "period": 1},
            {"day": 3, "period": 2},
        ],
    },
    {
        "code": "MATH3010",
        "name": "機率論",
        "credits": 3,
        "category": "elective",
        "teacher_email": "wu@ntnu.edu.tw",
        "prereqs": ["MATH2010"],
        "slots": [{"day": 4, "period": 1}, {"day": 4, "period": 2}],
    },
    # GE — general education
    {
        "code": "GETW1101",
        "name": "藝術與生活",
        "credits": 2,
        "category": "ge",
        "teacher_email": "tsai@ntnu.edu.tw",
        "prereqs": [],
        "slots": [{"day": 5, "period": 11}, {"day": 5, "period": 12}],
    },
    {
        "code": "GETW1102",
        "name": "臺灣文學概論",
        "credits": 2,
        "category": "ge",
        "teacher_email": "tsai@ntnu.edu.tw",
        "prereqs": [],
        "slots": [{"day": 2, "period": 1}, {"day": 2, "period": 2}],
    },
    {
        "code": "GETW1103",
        "name": "西洋哲學史",
        "credits": 3,
        "category": "ge",
        "teacher_email": "cheng@ntnu.edu.tw",
        "prereqs": [],
        "slots": [{"day": 4, "period": 12}, {"day": 4, "period": 13}, {"day": 4, "period": 14}],
    },
    {
        "code": "GETW1104",
        "name": "環境永續發展",
        "credits": 2,
        "category": "ge",
        "teacher_email": "cheng@ntnu.edu.tw",
        "prereqs": [],
        "slots": [{"day": 1, "period": 11}, {"day": 1, "period": 12}],
    },
    {
        "code": "GETW1105",
        "name": "心理學概論",
        "credits": 2,
        "category": "ge",
        "teacher_email": "cheng@ntnu.edu.tw",
        "prereqs": [],
        "slots": [{"day": 3, "period": 10}, {"day": 3, "period": 11}],
    },
    {
        "code": "GETW1106",
        "name": "社會學導論",
        "credits": 2,
        "category": "ge",
        "teacher_email": "tsai@ntnu.edu.tw",
        "prereqs": [],
        "slots": [{"day": 5, "period": 1}, {"day": 5, "period": 2}],
    },
]


# 5 team members + 1 sample tester
STUDENTS: list[dict] = [
    {"student_id": "41143203s", "name": "黃以謙", "department": "CSIE", "grade": 2},
    {"student_id": "41143204s", "name": "張呈義", "department": "CSIE", "grade": 2},
    {"student_id": "41143205s", "name": "呂益鈞", "department": "CSIE", "grade": 2},
    {"student_id": "41143206s", "name": "蔡政翰", "department": "CSIE", "grade": 2},
    {"student_id": "41143207s", "name": "周星瑀", "department": "CSIE", "grade": 2},
    {"student_id": "41143999s", "name": "示範學生", "department": "CSIE", "grade": 3},
]


class Command(BaseCommand):
    help = "Seed the local DB with realistic NTNU CSIE sample data (idempotent)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Delete all CourseRecord/TeacherRecord/StudentRecord rows first.",
        )

    def handle(self, *args: object, **options: object) -> None:
        if options.get("reset"):
            n_courses = CourseRecord.objects.count()
            n_teachers = TeacherRecord.objects.count()
            n_students = StudentRecord.objects.count()
            CourseRecord.objects.all().delete()
            TeacherRecord.objects.all().delete()
            StudentRecord.objects.all().delete()
            self.stdout.write(
                self.style.WARNING(
                    f"Reset: removed {n_courses} courses, "
                    f"{n_teachers} teachers, {n_students} students."
                )
            )

        teacher_lookup = self._seed_teachers()
        self._seed_courses(teacher_lookup)
        self._seed_students()

        self.stdout.write(
            self.style.SUCCESS(
                f"Seed complete: "
                f"{TeacherRecord.objects.count()} teachers, "
                f"{CourseRecord.objects.count()} courses, "
                f"{StudentRecord.objects.count()} students."
            )
        )

    def _seed_teachers(self) -> dict[str, TeacherRecord]:
        lookup: dict[str, TeacherRecord] = {}
        created_count = 0
        for data in TEACHERS:
            record, created = TeacherRecord.objects.update_or_create(
                email=data["email"],
                defaults={
                    "name": data["name"],
                    "department": data["department"],
                    "title": data["title"],
                },
            )
            lookup[data["email"]] = record
            if created:
                created_count += 1
        self.stdout.write(
            f"  teachers: {created_count} created, {len(TEACHERS) - created_count} updated"
        )
        return lookup

    def _seed_courses(self, teacher_lookup: dict[str, TeacherRecord]) -> None:
        created_count = 0
        for data in COURSES:
            teacher = teacher_lookup[data["teacher_email"]]
            _, created = CourseRecord.objects.update_or_create(
                code=data["code"],
                defaults={
                    "name": data["name"],
                    "credits": data["credits"],
                    "teacher": teacher,
                    "category": data["category"],
                    "prereq_codes": data["prereqs"],
                    "timeslots": data["slots"],
                },
            )
            if created:
                created_count += 1
        self.stdout.write(
            f"  courses: {created_count} created, {len(COURSES) - created_count} updated"
        )

    def _seed_students(self) -> None:
        created_count = 0
        for data in STUDENTS:
            _, created = StudentRecord.objects.update_or_create(
                student_id=data["student_id"],
                defaults={
                    "name": data["name"],
                    "department": data["department"],
                    "grade": data["grade"],
                },
            )
            if created:
                created_count += 1
        self.stdout.write(
            f"  students: {created_count} created, {len(STUDENTS) - created_count} updated"
        )
