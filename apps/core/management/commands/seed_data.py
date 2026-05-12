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
from apps.reviews.models import GradeDistributionRecord, ReviewRecord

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


# Historical grade distributions per course-year. Drives UC-12 (成績分佈)
# and the A+ rate badge on UC-1 search cards / UC-15 detail page.
# Rates sum to 1.0 per row.
GRADE_DISTRIBUTIONS: list[dict] = [
    # 資料結構 — 大二必修，給分嚴
    {"code": "CSIE2030", "year": "113-1", "a_plus": 0.18, "a": 0.32, "b": 0.34, "c_lower": 0.16},
    {"code": "CSIE2030", "year": "112-2", "a_plus": 0.15, "a": 0.30, "b": 0.38, "c_lower": 0.17},
    {"code": "CSIE2030", "year": "112-1", "a_plus": 0.22, "a": 0.28, "b": 0.36, "c_lower": 0.14},
    # 演算法概論 — 給分中等
    {"code": "CSIE3210", "year": "113-1", "a_plus": 0.25, "a": 0.35, "b": 0.30, "c_lower": 0.10},
    {"code": "CSIE3210", "year": "112-2", "a_plus": 0.20, "a": 0.40, "b": 0.28, "c_lower": 0.12},
    # 作業系統 — 給分中等偏嚴
    {"code": "CSIE3220", "year": "113-1", "a_plus": 0.20, "a": 0.30, "b": 0.34, "c_lower": 0.16},
    # 機器學習導論 — 高分課
    {"code": "CSIE4010", "year": "113-1", "a_plus": 0.42, "a": 0.36, "b": 0.18, "c_lower": 0.04},
    {"code": "CSIE4010", "year": "112-2", "a_plus": 0.38, "a": 0.40, "b": 0.18, "c_lower": 0.04},
    # 人工智慧
    {"code": "CSIE4070", "year": "113-1", "a_plus": 0.35, "a": 0.40, "b": 0.20, "c_lower": 0.05},
    # 通識普遍給分高
    {"code": "GETW1101", "year": "113-1", "a_plus": 0.55, "a": 0.35, "b": 0.08, "c_lower": 0.02},
    {"code": "GETW1102", "year": "113-1", "a_plus": 0.48, "a": 0.38, "b": 0.10, "c_lower": 0.04},
    # 微積分 — 大一最辛苦
    {"code": "MATH2010", "year": "113-1", "a_plus": 0.10, "a": 0.22, "b": 0.40, "c_lower": 0.28},
    {"code": "MATH2010", "year": "112-2", "a_plus": 0.08, "a": 0.24, "b": 0.42, "c_lower": 0.26},
]


_STRUCTURED_CSIE2030 = {
    "content": "從 array、list 一路講到 BBST 和 graph，課程節奏穩。",
    "teaching": "張老師會邊講邊板書 invariant，重觀念輕硬背。",
    "material": "課本 CLRS 第 3 版；老師講義有重點濃縮。",
    "homework": "每週一次 C++ programming，平均花 4–6 小時。",
    "grade": "HW 30% / midterm 30% / final 35% / 出席 5%。",
    "verdict": "整體推薦，扎實的資結課，做完所有 lab 期末考會穩。給分中等偏嚴。",
}

_STRUCTURED_CSIE4010 = {
    "content": "從監督式學習講到淺層神經網路，廣度為主深度為輔。",
    "teaching": "林老師講課條理分明，會搭配例子和 demo notebook。",
    "material": "投影片 + 林老師自製 lecture note，期末用 PRML 補充。",
    "homework": "兩次 programming + 一次小組期末 project，總量不重。",
    "grade": "HW 40% / project 40% / 出席 + 隨堂 20%。",
    "verdict": "甜課與內容兼具，必修等級的選修。想進 ML 領域強推。",
}


# 4 維評分樣本（teaching_quality / content_depth / workload / grading_sweetness 每維 0–5）。
# rating = 綜合分（也是 0–5），給 UC-11 多維度評分 + UC-13 結構化心得用。
# 大部分是 UC-11 純四維 + body 樣本；最後 2 筆帶 sections 是 UC-13 結構化心得樣本。
REVIEWS: list[dict] = [
    {
        "code": "CSIE2030", "semester": "113-1", "rating": 4, "teach": 5, "content": 5,
        "workload": 4, "grading": 3,
        "body": "張教授講解清楚，重點分明，但作業量偏多，要花不少時間練習。",
        "helpful": 24, "created_label": "2 週前",
    },
    {
        "code": "CSIE2030", "semester": "112-2", "rating": 5, "teach": 5, "content": 5,
        "workload": 4, "grading": 4,
        "body": "扎實的資結課，教授會帶大家從零實作。心得：先把 lab 寫完，期中考會穩。",
        "helpful": 38, "created_label": "上學期",
    },
    {
        "code": "CSIE2030", "semester": "113-1", "rating": 3, "teach": 4, "content": 4,
        "workload": 5, "grading": 2,
        "body": "課程內容OK，但給分偏嚴，期末考一題沒寫到就掉一個 grade。",
        "helpful": 12, "created_label": "1 個月前",
    },
    {
        "code": "CSIE3210", "semester": "113-1", "rating": 5, "teach": 5, "content": 5,
        "workload": 3, "grading": 4,
        "body": "陳老師最強的演算法課，作業有挑戰性但不會太痛苦。推薦。",
        "helpful": 45, "created_label": "3 週前",
    },
    {
        "code": "CSIE3210", "semester": "112-2", "rating": 4, "teach": 4, "content": 5,
        "workload": 4, "grading": 4,
        "body": "上課速度快，要自己跟著 textbook 預習。考試重觀念。",
        "helpful": 21, "created_label": "上學期",
    },
    {
        "code": "CSIE3220", "semester": "113-1", "rating": 4, "teach": 4, "content": 4,
        "workload": 4, "grading": 3,
        "body": "OS 內容硬，但黃老師會引導實作 xv6 lab，學完很有成就感。",
        "helpful": 18, "created_label": "5 天前",
    },
    {
        "code": "CSIE4010", "semester": "113-1", "rating": 5, "teach": 5, "content": 5,
        "workload": 3, "grading": 5,
        "body": "林老師的 ML 課，教材清楚、給分甜，必修等級的選修。",
        "helpful": 52, "created_label": "1 週前",
    },
    {
        "code": "CSIE4010", "semester": "112-2", "rating": 5, "teach": 5, "content": 4,
        "workload": 2, "grading": 5,
        "body": "輕鬆拿 A+ 的好課，但內容偏入門，想深入要自己看 paper。",
        "helpful": 30, "created_label": "上學期",
    },
    {
        "code": "CSIE4070", "semester": "113-1", "rating": 4, "teach": 4, "content": 5,
        "workload": 4, "grading": 4,
        "body": "AI 廣度夠，期末小組 project 要花一兩週做。",
        "helpful": 26, "created_label": "2 週前",
    },
    {
        "code": "MATH2010", "semester": "113-1", "rating": 3, "teach": 4, "content": 5,
        "workload": 5, "grading": 2,
        "body": "微積分基本盤，老師教得不錯但給分硬，作業多、考試也多。",
        "helpful": 15, "created_label": "3 週前",
    },
    {
        "code": "GETW1101", "semester": "113-1", "rating": 5, "teach": 4, "content": 3,
        "workload": 1, "grading": 5,
        "body": "輕鬆通識，蔡老師人很好，期末交一份報告就過。",
        "helpful": 41, "created_label": "1 週前",
    },
    {
        "code": "GETW1102", "semester": "113-1", "rating": 4, "teach": 4, "content": 4,
        "workload": 2, "grading": 4,
        "body": "想了解台灣文學的可以選，老師有時候很愛聊個人故事。",
        "helpful": 22, "created_label": "2 週前",
    },
    # UC-13 結構化心得樣本（body 為總評，sections 帶 6 段）
    {
        "code": "CSIE2030", "semester": "113-1", "rating": 4, "teach": 5, "content": 5,
        "workload": 4, "grading": 3,
        "body": _STRUCTURED_CSIE2030["verdict"],
        "sections": _STRUCTURED_CSIE2030,
        "helpful": 67, "created_label": "本學期",
    },
    {
        "code": "CSIE4010", "semester": "112-2", "rating": 5, "teach": 5, "content": 4,
        "workload": 2, "grading": 5,
        "body": _STRUCTURED_CSIE4010["verdict"],
        "sections": _STRUCTURED_CSIE4010,
        "helpful": 89, "created_label": "上學期",
    },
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
            n_reviews = ReviewRecord.objects.count()
            n_grades = GradeDistributionRecord.objects.count()
            ReviewRecord.objects.all().delete()
            GradeDistributionRecord.objects.all().delete()
            CourseRecord.objects.all().delete()
            TeacherRecord.objects.all().delete()
            StudentRecord.objects.all().delete()
            self.stdout.write(
                self.style.WARNING(
                    f"Reset: removed {n_courses} courses, "
                    f"{n_teachers} teachers, {n_students} students, "
                    f"{n_reviews} reviews, {n_grades} grade rows."
                )
            )

        teacher_lookup = self._seed_teachers()
        course_lookup = self._seed_courses(teacher_lookup)
        self._seed_students()
        self._seed_grade_distributions(course_lookup)
        self._seed_reviews(course_lookup)

        self.stdout.write(
            self.style.SUCCESS(
                f"Seed complete: "
                f"{TeacherRecord.objects.count()} teachers, "
                f"{CourseRecord.objects.count()} courses, "
                f"{StudentRecord.objects.count()} students, "
                f"{ReviewRecord.objects.count()} reviews, "
                f"{GradeDistributionRecord.objects.count()} grade rows."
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

    def _seed_courses(
        self, teacher_lookup: dict[str, TeacherRecord],
    ) -> dict[str, CourseRecord]:
        created_count = 0
        lookup: dict[str, CourseRecord] = {}
        for data in COURSES:
            teacher = teacher_lookup[data["teacher_email"]]
            record, created = CourseRecord.objects.update_or_create(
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
            lookup[data["code"]] = record
            if created:
                created_count += 1
        self.stdout.write(
            f"  courses: {created_count} created, {len(COURSES) - created_count} updated"
        )
        return lookup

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

    def _seed_grade_distributions(
        self, course_lookup: dict[str, CourseRecord],
    ) -> None:
        created_count = 0
        for data in GRADE_DISTRIBUTIONS:
            course = course_lookup.get(data["code"])
            if course is None:
                continue
            _, created = GradeDistributionRecord.objects.update_or_create(
                course=course,
                year=data["year"],
                defaults={
                    "a_plus_rate": data["a_plus"],
                    "a_rate": data["a"],
                    "b_rate": data["b"],
                    "c_or_lower_rate": data["c_lower"],
                },
            )
            if created:
                created_count += 1
        self.stdout.write(
            f"  grade distributions: {created_count} created, "
            f"{len(GRADE_DISTRIBUTIONS) - created_count} updated"
        )

    def _seed_reviews(
        self, course_lookup: dict[str, CourseRecord],
    ) -> None:
        # Reviews are content (not identity); re-seeding should not duplicate
        # rows. Use (course, semester, body) as the natural key.
        created_count = 0
        for data in REVIEWS:
            course = course_lookup.get(data["code"])
            if course is None:
                continue
            _, created = ReviewRecord.objects.update_or_create(
                course=course,
                semester=data["semester"],
                body=data["body"],
                defaults={
                    "rating": data["rating"],
                    "teaching_quality": data["teach"],
                    "content_depth": data["content"],
                    "workload": data["workload"],
                    "grading_sweetness": data["grading"],
                    "helpful": data["helpful"],
                    "created_label": data["created_label"],
                    "sections": data.get("sections", {}),
                    "is_anonymous": True,
                },
            )
            if created:
                created_count += 1
        self.stdout.write(
            f"  reviews: {created_count} created, {len(REVIEWS) - created_count} updated"
        )
