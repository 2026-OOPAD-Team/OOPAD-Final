"""Seed the local database with realistic NTNU CSIE sample data.

Idempotent — safe to re-run. Uses ``update_or_create`` so existing rows
are updated rather than duplicated.

Usage:
    python manage.py seed_data
    python manage.py seed_data --reset    # delete all seeded rows first
"""
from __future__ import annotations

import os

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandParser
from django.db import transaction

from apps.core import semester as current_semester
from apps.core.models import (
    CourseOffering,
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.graduation.models import (
    CourseOfferingRecord,
    GraduationRequirementRecord,
    RequirementCourseRecord,
    RequirementRuleRecord,
    StudentCreditBucketRecord,
    StudentIdentityRecord,
)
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


# Demo data references REAL NTNU catalog courses only (CSU/CSC = 資工系,
# 01UG = 通識). The metadata below is a snapshot of the scraped catalog so
# the demo still works on an empty database; when the real importer has
# already populated a code, the existing row wins and is left untouched
# (see ``_seed_courses``).
#
# The previous seed invented 24 fake CSIE*/MATH*/GETW* courses; those are
# now removed on every run via ``LEGACY_DEMO_CODES`` cleanup.
COURSES: list[dict] = [
    # 資工系必修 track
    {
        "code": "CSU0001", "name": "程式設計（一）", "credits": 3,
        "category": "required", "prereqs": [],
        "slots": [{"day": 3, "period": 8}, {"day": 3, "period": 9}, {"day": 5, "period": 7}],
    },
    {
        "code": "CSU0002", "name": "程式設計（二）", "credits": 3,
        "category": "required", "prereqs": ["CSU0001"],
        "slots": [{"day": 1, "period": 7}, {"day": 3, "period": 8}, {"day": 3, "period": 9}],
    },
    {
        "code": "CSU0013", "name": "資料結構", "credits": 3,
        "category": "required", "prereqs": ["CSU0001"],
        "slots": [{"day": 1, "period": 8}, {"day": 1, "period": 9}, {"day": 4, "period": 2}],
    },
    {
        "code": "CSU0018", "name": "演算法", "credits": 3,
        "category": "required", "prereqs": ["CSU0001"],
        "slots": [{"day": 2, "period": 3}, {"day": 2, "period": 4}, {"day": 4, "period": 2}],
    },
    {
        "code": "CSU0029", "name": "計算機結構", "credits": 3,
        "category": "required", "prereqs": [],
        "slots": [{"day": 2, "period": 2}, {"day": 4, "period": 3}, {"day": 4, "period": 4}],
    },
    # 資工系選修
    {
        "code": "CSU0011", "name": "離散數學", "credits": 3,
        "category": "elective", "prereqs": [],
        "slots": [{"day": 1, "period": 8}, {"day": 5, "period": 3}, {"day": 5, "period": 4}],
    },
    {
        "code": "CSU0033", "name": "作業系統", "credits": 3,
        "category": "elective", "prereqs": [],
        "slots": [{"day": 1, "period": 8}, {"day": 1, "period": 9}, {"day": 5, "period": 3}],
    },
    {
        "code": "CSU0019", "name": "計算機網路", "credits": 3,
        "category": "elective", "prereqs": [],
        "slots": [{"day": 2, "period": 8}, {"day": 2, "period": 9}, {"day": 4, "period": 7}],
    },
    {
        "code": "CSC0005", "name": "物件導向分析與設計", "credits": 3,
        "category": "elective", "prereqs": [],
        "slots": [{"day": 5, "period": 2}, {"day": 5, "period": 3}, {"day": 5, "period": 4}],
    },
    {
        "code": "CSC9016", "name": "人工智慧", "credits": 3,
        "category": "elective", "prereqs": [],
        "slots": [{"day": 4, "period": 2}, {"day": 4, "period": 3}, {"day": 4, "period": 4}],
    },
    {
        "code": "CSC0023", "name": "自然語言處理", "credits": 3,
        "category": "elective", "prereqs": [],
        "slots": [{"day": 2, "period": 2}, {"day": 2, "period": 3}, {"day": 2, "period": 4}],
    },
    {
        "code": "CSC0032", "name": "類神經網路", "credits": 3,
        "category": "elective", "prereqs": [],
        "slots": [{"day": 3, "period": 2}, {"day": 3, "period": 3}, {"day": 3, "period": 4}],
    },
    {
        "code": "CSC0037", "name": "生物資訊", "credits": 3,
        "category": "elective", "prereqs": [],
        "slots": [{"day": 3, "period": 2}, {"day": 3, "period": 3}, {"day": 3, "period": 4}],
    },
    {
        "code": "CSC0020", "name": "分散式處理系統", "credits": 3,
        "category": "elective", "prereqs": [],
        "slots": [{"day": 1, "period": 10}, {"day": 1, "period": 11}, {"day": 1, "period": 12}],
    },
    {
        "code": "CSC0065", "name": "資訊系統專論（一）", "credits": 3,
        "category": "elective", "prereqs": [],
        "slots": [{"day": 5, "period": 7}, {"day": 5, "period": 8}, {"day": 5, "period": 9}],
    },
    # 通識
    {
        "code": "01UG003",
        "name": (
            "西洋古典音樂 [ 97-105入學：藝術與美感 ；"
            "106-108入學：藝術與美感  ；109起入學：人文藝術 ]"
        ),
        "credits": 2, "category": "ge", "prereqs": [],
        "slots": [{"day": 4, "period": 8}, {"day": 4, "period": 9}],
    },
    {
        "code": "01UG004",
        "name": (
            "音樂鑑賞 [ 97-105入學：藝術與美感 ；"
            "106-108入學：藝術與美感  ；109起入學：人文藝術 ]"
        ),
        "credits": 2, "category": "ge", "prereqs": [],
        "slots": [{"day": 2, "period": 8}, {"day": 2, "period": 9}],
    },
    {
        "code": "01UG006",
        "name": (
            "臺灣小說選讀 [ 97-105入學：藝術與美感 ；"
            "106-108入學：語言與文學 藝術與美感  ；109起入學：人文藝術 ]"
        ),
        "credits": 2, "category": "ge", "prereqs": [],
        "slots": [{"day": 3, "period": 3}, {"day": 3, "period": 4}],
    },
    {
        "code": "01UG011",
        "name": (
            "亞裔美國文學與電影的藝術形式 [ 97-105入學：藝術與美感 ；"
            "106-108入學：語言與文學 藝術與美感  ；109起入學：人文藝術 ]"
        ),
        "credits": 2, "category": "ge", "prereqs": [],
        "slots": [{"day": 4, "period": 10}, {"day": 4, "period": 11}],
    },
]


# Courses owned by the demo teacher account so UC-18 (course editing +
# update notifications) is demoable end-to-end: both are 114-2 courses
# the demo students are enrolled in. This intentionally overrides the
# scraped instructor on these two rows.
TEACHER_OWNED_COURSES: dict[str, str] = {
    "CSU0018": "lin@ntnu.edu.tw",
    "CSC0005": "lin@ntnu.edu.tw",
}


# The pre-v2 fake demo catalog. Cleaned up on every run so redeploying
# over an old database drops the invented courses and everything that
# referenced them.
LEGACY_DEMO_CODES: list[str] = [
    "CSIE1010", "CSIE1020", "CSIE2030", "CSIE2040", "CSIE2050",
    "CSIE3210", "CSIE3220", "CSIE3230",
    "CSIE4010", "CSIE4020", "CSIE4030", "CSIE4040", "CSIE4050",
    "CSIE4060", "CSIE4070", "CSIE4080",
    "MATH2010", "MATH3010",
    "GETW1101", "GETW1102", "GETW1103", "GETW1104", "GETW1105", "GETW1106",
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
    {"code": "CSU0013", "year": "114-1", "a_plus": 0.18, "a": 0.32, "b": 0.34, "c_lower": 0.16},
    {"code": "CSU0013", "year": "113-1", "a_plus": 0.15, "a": 0.30, "b": 0.38, "c_lower": 0.17},
    {"code": "CSU0013", "year": "112-1", "a_plus": 0.22, "a": 0.28, "b": 0.36, "c_lower": 0.14},
    # 演算法 — 給分中等
    {"code": "CSU0018", "year": "113-2", "a_plus": 0.25, "a": 0.35, "b": 0.30, "c_lower": 0.10},
    {"code": "CSU0018", "year": "112-2", "a_plus": 0.20, "a": 0.40, "b": 0.28, "c_lower": 0.12},
    # 作業系統 — 給分中等偏嚴
    {"code": "CSU0033", "year": "113-2", "a_plus": 0.20, "a": 0.30, "b": 0.34, "c_lower": 0.16},
    # 類神經網路 — 高分課
    {"code": "CSC0032", "year": "113-2", "a_plus": 0.42, "a": 0.36, "b": 0.18, "c_lower": 0.04},
    {"code": "CSC0032", "year": "112-2", "a_plus": 0.38, "a": 0.40, "b": 0.18, "c_lower": 0.04},
    # 人工智慧
    {"code": "CSC9016", "year": "113-2", "a_plus": 0.35, "a": 0.40, "b": 0.20, "c_lower": 0.05},
    # 物件導向分析與設計
    {"code": "CSC0005", "year": "113-2", "a_plus": 0.30, "a": 0.42, "b": 0.22, "c_lower": 0.06},
    # 通識普遍給分高
    {"code": "01UG003", "year": "114-1", "a_plus": 0.55, "a": 0.35, "b": 0.08, "c_lower": 0.02},
    {"code": "01UG006", "year": "113-2", "a_plus": 0.48, "a": 0.38, "b": 0.10, "c_lower": 0.04},
]


_STRUCTURED_CSU0013 = {
    "content": "從 array、list 一路講到 BBST 和 graph，課程節奏穩。",
    "teaching": "老師會邊講邊板書 invariant，重觀念輕硬背。",
    "material": "課本 CLRS 第 3 版；老師講義有重點濃縮。",
    "homework": "每週一次 C++ programming，平均花 4–6 小時。",
    "grade": "HW 30% / midterm 30% / final 35% / 出席 5%。",
    "verdict": "整體推薦，扎實的資結課，做完所有 lab 期末考會穩。給分中等偏嚴。",
}

_STRUCTURED_CSC0032 = {
    "content": "從監督式學習講到淺層神經網路，廣度為主深度為輔。",
    "teaching": "老師講課條理分明，會搭配例子和 demo notebook。",
    "material": "投影片 + 自製 lecture note，期末用 PRML 補充。",
    "homework": "兩次 programming + 一次小組期末 project，總量不重。",
    "grade": "HW 40% / project 40% / 出席 + 隨堂 20%。",
    "verdict": "甜課與內容兼具，必修等級的選修。想進 ML 領域強推。",
}


# 4 維評分樣本（teaching_quality / content_depth / workload / grading_sweetness 每維 0–5）。
# rating = 綜合分（也是 0–5），給 UC-11 多維度評分 + UC-13 結構化心得用。
# 大部分是 UC-11 純四維 + body 樣本；最後 2 筆帶 sections 是 UC-13 結構化心得樣本。
REVIEWS: list[dict] = [
    {
        "code": "CSU0013", "semester": "114-1", "rating": 4, "teach": 5, "content": 5,
        "workload": 4, "grading": 3,
        "body": "教授講解清楚，重點分明，但作業量偏多，要花不少時間練習。",
        "helpful": 24, "created_label": "上學期",
    },
    {
        "code": "CSU0013", "semester": "113-1", "rating": 5, "teach": 5, "content": 5,
        "workload": 4, "grading": 4,
        "body": "扎實的資結課，教授會帶大家從零實作。心得：先把 lab 寫完，期中考會穩。",
        "helpful": 38, "created_label": "去年",
    },
    {
        "code": "CSU0013", "semester": "114-1", "rating": 3, "teach": 4, "content": 4,
        "workload": 5, "grading": 2,
        "body": "課程內容OK，但給分偏嚴，期末考一題沒寫到就掉一個 grade。",
        "helpful": 12, "created_label": "上學期",
    },
    {
        "code": "CSU0018", "semester": "113-2", "rating": 5, "teach": 5, "content": 5,
        "workload": 3, "grading": 4,
        "body": "最強的演算法課，作業有挑戰性但不會太痛苦。推薦。",
        "helpful": 45, "created_label": "去年",
    },
    {
        "code": "CSU0018", "semester": "112-2", "rating": 4, "teach": 4, "content": 5,
        "workload": 4, "grading": 4,
        "body": "上課速度快，要自己跟著 textbook 預習。考試重觀念。",
        "helpful": 21, "created_label": "前年",
    },
    {
        "code": "CSU0033", "semester": "113-2", "rating": 4, "teach": 4, "content": 4,
        "workload": 4, "grading": 3,
        "body": "OS 內容硬，但老師會引導實作 xv6 lab，學完很有成就感。",
        "helpful": 18, "created_label": "去年",
    },
    {
        "code": "CSC0032", "semester": "113-2", "rating": 5, "teach": 5, "content": 5,
        "workload": 3, "grading": 5,
        "body": "類神經網路課程教材清楚、給分甜，必修等級的選修。",
        "helpful": 52, "created_label": "去年",
    },
    {
        "code": "CSC0032", "semester": "112-2", "rating": 5, "teach": 5, "content": 4,
        "workload": 2, "grading": 5,
        "body": "輕鬆拿 A+ 的好課，但內容偏入門，想深入要自己看 paper。",
        "helpful": 30, "created_label": "前年",
    },
    {
        "code": "CSC9016", "semester": "113-2", "rating": 4, "teach": 4, "content": 5,
        "workload": 4, "grading": 4,
        "body": "AI 廣度夠，期末小組 project 要花一兩週做。",
        "helpful": 26, "created_label": "去年",
    },
    {
        "code": "CSC0005", "semester": "113-2", "rating": 5, "teach": 5, "content": 5,
        "workload": 3, "grading": 4,
        "body": (
            "用 UML 和 design pattern 重新理解整個軟體開發流程，"
            "期末專題做一個完整系統，收穫很大。"
        ),
        "helpful": 33, "created_label": "去年",
    },
    {
        "code": "01UG003", "semester": "114-1", "rating": 5, "teach": 4, "content": 3,
        "workload": 1, "grading": 5,
        "body": "輕鬆通識，老師人很好，期末交一份報告就過。",
        "helpful": 41, "created_label": "上學期",
    },
    {
        "code": "01UG006", "semester": "113-2", "rating": 4, "teach": 4, "content": 4,
        "workload": 2, "grading": 4,
        "body": "想了解台灣文學的可以選，老師有時候很愛聊個人故事。",
        "helpful": 22, "created_label": "去年",
    },
    # UC-13 結構化心得樣本（body 為總評，sections 帶 6 段）
    {
        "code": "CSU0013", "semester": "114-1", "rating": 4, "teach": 5, "content": 5,
        "workload": 4, "grading": 3,
        "body": _STRUCTURED_CSU0013["verdict"],
        "sections": _STRUCTURED_CSU0013,
        "helpful": 67, "created_label": "上學期",
    },
    {
        "code": "CSC0032", "semester": "113-2", "rating": 5, "teach": 5, "content": 4,
        "workload": 2, "grading": 5,
        "body": _STRUCTURED_CSC0032["verdict"],
        "sections": _STRUCTURED_CSC0032,
        "helpful": 89, "created_label": "去年",
    },
]


# ---------------------------------------------------------------------------
# Graduation requirements.
#
# The MAJOR identity is no longer hand-written: ``_seed_graduation_
# requirements`` imports the real 資訊工程學系課程架構(115) from the
# committed JSON dump (scraped from the courseap2 系所課架查詢 service),
# so the demo's 畢業地圖 is real data. Only the two PROGRAMS below stay
# seed-defined — NTNU publishes no machine-readable program rules.
# ---------------------------------------------------------------------------

# The real imported major every demo student attaches to.
REAL_MAJOR_CODE = "SU47-U1-115"

# JSON dump produced by ``import_course_structure --scrape-all``.
STRUCTURES_JSON = "data/course_structures_115.json"

# Pre-v2 hand-written major; cleaned up like the fake course catalog.
LEGACY_MAJOR_CODE = "CSIE-MAJOR-113"

# ---------------------------------------------------------------------------
# Bulk demo stats — review bodies rotated deterministically over the
# demo-visible slice of the real catalog (課架-linked courses + GE
# filler + the seed list) so rating sorts, A+ filters, and review
# averages have data on the demo instance. Values derive from a hash of
# the course code: every seed run regenerates the exact same rows.
# ---------------------------------------------------------------------------

BULK_REVIEW_BODIES: tuple[str, ...] = (
    "課程內容紮實，作業有挑戰性但收穫很多，推薦給想深入這個主題的人。",
    "老師上課條理清楚，考試範圍明確，按部就班準備就能拿到不錯的成績。",
    "課堂氣氛輕鬆，期末專題可以自由發揮，整體負擔中等，值得一修。",
    "教材偏理論，建議搭配實作練習；助教時間很有幫助，問問題都答得很細。",
    "進度偏快，需要課後花時間消化，但學完真的有把基礎打穩的感覺。",
    "給分大方、出席要求不嚴，適合想兼顧其他重課的學期選修。",
    "小組報告占比高，找到可靠組員體驗會好很多；內容本身蠻實用的。",
    "每週都有小考，平時要跟上進度，期末反而輕鬆，整體規劃得不錯。",
)

# Cap so deploy-time seeding stays bounded even on the 13K-row catalog.
BULK_STAT_TARGET_CAP = 200

GRADUATION_REQUIREMENTS: list[dict] = [
    {
        "type": "program",
        "code": "AI-PROGRAM-113",
        "name": "人工智慧學程",
        "academic_year": 113,
        "total_credits": 9,
        "rules": [
            {
                "name": "AI 核心課程",
                "code_prefix": "CSC",
                "min_credits": 9,
                "courses": [
                    ("CSC9016", True), ("CSC0023", True), ("CSC0032", True),
                ],
            },
        ],
    },
    {
        "type": "program",
        "code": "DATA-PROGRAM-113",
        "name": "資料工程學程",
        "academic_year": 113,
        "total_credits": 9,
        "rules": [
            {
                "name": "資料工程核心",
                "code_prefix": "CSC",
                "min_credits": 9,
                "courses": [
                    ("CSC0020", True), ("CSC0037", True), ("CSC0065", True),
                ],
            },
        ],
    },
]


# Which requirement each demo student has joined.
# 41143203s is the documented headline demo account (the one in the
# README), so it carries TWO identities — a CSIE major plus the AI
# program — so a grader logging in with the documented credential
# immediately sees the 跨身分學生 (cross-identity student) feature on the
# graduation dashboard instead of single-identity behaviour.
STUDENT_IDENTITIES: dict[str, list[str]] = {
    "41143203s": [REAL_MAJOR_CODE, "AI-PROGRAM-113"],
    "41143204s": [REAL_MAJOR_CODE, "AI-PROGRAM-113"],
    "41143205s": [REAL_MAJOR_CODE],
    "41143206s": [REAL_MAJOR_CODE, "DATA-PROGRAM-113"],
    "41143207s": [REAL_MAJOR_CODE],
    "41143999s": [REAL_MAJOR_CODE],
}


# Per-student enrollment timeline. Each row is (semester, course_code, status).
# COMPLETED is for past terms, ENROLLED and PLANNED are the term the demo
# student is sitting in. Credits are inferred from CourseRecord and stored
# alongside the enrollment so totals stay correct even if the catalog changes.
#
# The semesters below are authored against ``ENROLLMENT_BASE_CODE`` and
# re-anchored onto the configured term by ``rebase_semester`` at seed
# time — read them as "this term", "one term ago", "two terms ago". Do
# not add a literal term here expecting it to survive a rollover.
STUDENT_ENROLLMENTS: dict[str, list[tuple[str, str, str]]] = {
    # grade=2 students: admitted 113, currently in 114-2 (大二下).
    # Each 114-2 schedule was checked against the real timeslots for
    # zero conflicts; CSC9016 deliberately stays OUT of any base
    # schedule because it clashes with CSU0018/CSU0029 — that makes it
    # honest demo material for the conflict UI as a candidate.
    "41143203s": [
        ("113-1", "CSU0001", "completed"),
        ("113-1", "01UG004", "completed"),
        ("113-2", "CSU0002", "completed"),
        ("113-2", "01UG003", "completed"),
        ("114-1", "CSU0013", "completed"),
        ("114-1", "01UG006", "completed"),
        ("114-2", "CSU0018", "enrolled"),
        ("114-2", "CSU0029", "enrolled"),
        ("114-2", "CSC0005", "enrolled"),
        ("114-2", "01UG011", "enrolled"),
        ("114-2", "CSU0019", "planned"),
        ("114-2", "CSC0032", "planned"),
    ],
    "41143204s": [
        ("113-1", "CSU0001", "completed"),
        ("113-1", "01UG004", "completed"),
        ("113-2", "CSU0002", "completed"),
        ("113-2", "CSU0011", "completed"),
        ("113-2", "01UG006", "completed"),
        ("114-1", "CSU0013", "completed"),
        ("114-2", "CSU0018", "enrolled"),
        ("114-2", "CSC0032", "enrolled"),
        ("114-2", "01UG003", "enrolled"),
    ],
    "41143205s": [
        ("113-1", "CSU0001", "completed"),
        ("113-1", "01UG006", "completed"),
        ("113-2", "CSU0002", "completed"),
        ("113-2", "CSU0033", "completed"),
        ("114-1", "CSU0013", "completed"),
        ("114-2", "CSU0029", "enrolled"),
        ("114-2", "CSC0005", "enrolled"),
    ],
    "41143206s": [
        ("113-1", "CSU0001", "completed"),
        ("113-1", "01UG003", "completed"),
        ("113-2", "CSU0002", "completed"),
        ("113-2", "CSU0011", "completed"),
        ("114-1", "CSU0013", "completed"),
        ("114-1", "01UG004", "completed"),
        ("114-2", "CSU0018", "enrolled"),
        ("114-2", "CSC0020", "enrolled"),
        ("114-2", "CSC0037", "enrolled"),
    ],
    "41143207s": [
        ("113-1", "CSU0001", "completed"),
        ("113-1", "01UG003", "completed"),
        ("113-1", "01UG004", "completed"),
        ("113-2", "CSU0002", "completed"),
        ("113-2", "01UG006", "completed"),
        ("114-1", "CSU0013", "completed"),
        ("114-2", "CSU0029", "enrolled"),
    ],
    "41143999s": [
        # grade=3 — admitted 112, a fuller two-year history.
        ("112-1", "CSU0001", "completed"),
        ("112-1", "01UG003", "completed"),
        ("112-2", "CSU0002", "completed"),
        ("112-2", "CSU0011", "completed"),
        ("112-2", "01UG004", "completed"),
        ("113-1", "CSU0013", "completed"),
        ("113-1", "01UG006", "completed"),
        ("113-2", "CSU0018", "completed"),
        ("113-2", "CSU0029", "completed"),
        ("114-1", "01UG011", "completed"),
        ("114-2", "CSU0033", "enrolled"),
        ("114-2", "CSC9016", "enrolled"),
        ("114-2", "CSC0023", "planned"),
    ],
}


# Historical CourseOfferingRecord rows. UC-7 feasibility check uses these to
# warn "course never offered" when a target semester comes before any prior
# offering. CSIE required-track courses offered every year; GE pool offered
# multiple terms.
COURSE_OFFERINGS: list[tuple[str, list[str]]] = [
    ("CSU0001", ["111-1", "112-1", "113-1", "114-1"]),
    ("CSU0002", ["111-2", "112-2", "113-2", "114-2"]),
    ("CSU0013", ["111-1", "112-1", "113-1", "114-1"]),
    ("CSU0018", ["111-2", "112-2", "113-2", "114-2"]),
    ("CSU0029", ["111-2", "112-2", "113-2", "114-2"]),
    ("CSU0011", ["111-2", "112-2", "113-2", "114-2"]),
    ("CSU0033", ["111-2", "112-2", "113-2", "114-2"]),
    ("CSU0019", ["111-2", "112-2", "113-2", "114-2"]),
    ("CSC0005", ["111-2", "112-2", "113-2", "114-2"]),
    ("CSC9016", ["113-2", "114-2"]),
    ("CSC0023", ["111-2", "112-2", "113-2", "114-2"]),
    ("CSC0032", ["111-2", "112-2", "113-2", "114-2"]),
    ("CSC0037", ["111-2", "114-2"]),
    ("CSC0020", ["111-2", "112-2", "113-2", "114-2"]),
    ("CSC0065", ["114-2"]),
    ("01UG003", ["112-1", "112-2", "113-1", "113-2", "114-1", "114-2"]),
    ("01UG004", ["112-1", "112-2", "113-1", "113-2", "114-1", "114-2"]),
    ("01UG006", ["112-1", "112-2", "113-1", "113-2", "114-1", "114-2"]),
    ("01UG011", ["112-1", "112-2", "113-1", "113-2", "114-1", "114-2"]),
]


# The term ``STUDENT_ENROLLMENTS`` is written against. Its rows are the
# demo student's CURRENT term; everything earlier is their history.
ENROLLMENT_BASE_CODE = "114-2"


def _half_year_index(year: int, term: int) -> int:
    """Order a term on a single axis of half-years (autumn 0, spring 1).

    暑修 (term 3) rides on the tail of the same academic year's spring
    half and shares spring's index. No authored row is a summer term, and
    a summer CURRENT term is handled by the verbatim branch in
    ``rebase_semester``, so the shared index is never observable.
    """
    return year * 2 + (0 if term == 1 else 1)


def rebase_semester(code: str) -> str:
    """Re-anchor one authored demo semester onto the configured term.

    ``STUDENT_ENROLLMENTS`` is a narrative — 本學期, 上學期, the term
    before that — that happens to be written down as 114-2 and earlier.
    Seeding it verbatim was survivable while the app only *labelled* the
    current term, but the active-schedule queries now SCOPE to it, so a
    database seeded at 115-1 handed the demo student a timetable, an ICS
    export and a planner that were all empty: their enrollments existed
    but belonged to a term nobody was reading. Shifting the whole
    timeline keeps the story intact at any term, and keeps COMPLETED
    rows strictly in the past where the credit buckets expect them.
    """
    if code == ENROLLMENT_BASE_CODE:
        # Verbatim, so a 暑修 (term 3) configuration puts its ENROLLED
        # rows in 暑修 instead of the spring term sharing its index.
        return current_semester.CODE
    base_year, base_term = current_semester.parse_code(ENROLLMENT_BASE_CODE)
    shift = (
        _half_year_index(current_semester.YEAR, current_semester.TERM)
        - _half_year_index(base_year, base_term)
    )
    index = _half_year_index(*current_semester.parse_code(code)) + shift
    return f"{index // 2}-{index % 2 + 1}"


def _codes_offered_in_term_half(term: int) -> list[str]:
    """Course codes whose timeline puts them in the ``term`` half of a year.

    ``COURSE_OFFERINGS`` is a fixed list of past semesters, but what it
    encodes about a course is its pattern: 資料結構 is an autumn course,
    演算法 is a spring course. Reading the pattern instead of the literal
    semester strings is what lets a seeded database stay coherent after
    the current term rolls past the last year listed above.
    """
    return [
        code
        for code, semesters in COURSE_OFFERINGS
        if any(current_semester.parse_code(s)[1] == term for s in semesters)
    ]


# The two ``STUDENT_ENROLLMENTS`` statuses that describe a course the
# student is sitting in RIGHT NOW rather than one already behind them.
ACTIVE_ENROLLMENT_STATUSES: frozenset[str] = frozenset({"enrolled", "planned"})


def demo_active_codes_this_term() -> list[str]:
    """Course codes the rebased demo timeline puts a student in this term.

    ``rebase_semester`` shifts the whole authored timeline onto the
    configured term, so WHICH courses are ENROLLED / PLANNED now follows
    the configuration and no longer follows the half of the year those
    rows were written against: a 114-2 spring row becomes a 115-1 autumn
    enrollment. The current-term offering roster has to cover these
    codes, or the same database that seats a student in 演算法 also says
    演算法 does not run this term.
    """
    codes: list[str] = []
    for rows in STUDENT_ENROLLMENTS.values():
        for semester, course_code, status in rows:
            if status not in ACTIVE_ENROLLMENT_STATUSES:
                continue
            if rebase_semester(semester) != current_semester.CODE:
                continue
            if course_code not in codes:
                codes.append(course_code)
    return codes


# Demo password for the seeded student/teacher accounts. Overridable via
# DJANGO_DEMO_PASSWORD so a deployment can rotate the shared demo login
# without editing source. The admin superuser password is handled
# separately (DJANGO_ADMIN_PASSWORD, no default) — never reuse this value
# for the superuser.
_DEMO_PASSWORD = os.environ.get("DJANGO_DEMO_PASSWORD", "demo1234")  # noqa: S105


def _env_flag(name: str, *, default: bool = False) -> bool:
    """Parse a boolean environment flag (1/true/yes/on, case-insensitive)."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class Command(BaseCommand):
    help = "Seed the local DB with realistic NTNU CSIE sample data (idempotent)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Delete all CourseRecord/TeacherRecord/StudentRecord rows first.",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help=(
                "Re-assert the demo timeline (enrollments, identities, "
                "teacher re-point) even on an already-initialised DB. "
                "Without this, those user-mutable rows are seeded only on "
                "a fresh DB so a redeploy never reverts a student's "
                "enrollment or a re-assigned instructor (F03)."
            ),
        )

    @transaction.atomic
    def handle(self, *args: object, **options: object) -> None:
        if options.get("reset"):
            self._reset_all()

        # Deploy safety (F03): the demo timeline is user-mutable data. Seed
        # it only when the DB has not been initialised yet (no StudentRecord)
        # or when --force is given. Compute the sentinel ONCE, before any
        # seeding, so mid-run inserts don't flip it. Account creation and the
        # Tier 0 A admin-password hardening (_seed_users) always run.
        force = bool(options.get("force"))
        already_initialised = StudentRecord.objects.exists()
        seed_demo = force or not already_initialised
        # F02: synthetic grade/review fiction is additionally gated behind an
        # env flag (default OFF) so production never ships demo statistics,
        # even on a --force reseed. Local demos opt in via the env var.
        demo_stats = seed_demo and _env_flag("DJANGO_SEED_DEMO_STATS")

        self._cleanup_legacy_demo()

        teacher_lookup = self._seed_teachers()
        course_lookup = self._seed_courses(teacher_lookup, repoint=seed_demo)
        student_lookup = self._seed_students()
        self._seed_users(student_lookup, teacher_lookup)

        if demo_stats:
            self._seed_grade_distributions(course_lookup)
            self._seed_reviews(course_lookup)

        if seed_demo:
            requirement_lookup = self._seed_graduation_requirements(course_lookup)
            self._seed_student_identities(student_lookup, requirement_lookup)
            self._seed_course_offerings(course_lookup)
            self._seed_current_offerings(course_lookup)
            self._seed_student_enrollments(student_lookup, course_lookup)
            if demo_stats:
                # After the graduation requirements exist so 課架-linked
                # courses (the recommendation surfaces) land in the slice.
                self._seed_bulk_demo_stats()
            # Buckets derive from the completed timeline (not hand-written
            # numbers) so the UC-6 dashboard always agrees with the records.
            self._sync_credit_buckets(student_lookup)
        else:
            self.stdout.write(
                "  demo timeline: skipped (DB already initialised; "
                "pass --force to re-seed)"
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seed complete: "
                f"{TeacherRecord.objects.count()} teachers, "
                f"{CourseRecord.objects.count()} courses, "
                f"{StudentRecord.objects.count()} students, "
                f"{User.objects.count()} users, "
                f"{ReviewRecord.objects.count()} reviews, "
                f"{GradeDistributionRecord.objects.count()} grade rows, "
                f"{GraduationRequirementRecord.objects.count()} requirements, "
                f"{StudentIdentityRecord.objects.count()} identities, "
                f"{StudentCreditBucketRecord.objects.count()} credit buckets, "
                f"{StudentCourseEnrollmentRecord.objects.count()} enrollments, "
                f"{CourseOfferingRecord.objects.count()} historical offerings."
            )
        )

    def _reset_all(self) -> None:
        """Wipe everything we seed so subsequent inserts start clean."""
        # Order matters: leaves first, then trunk, otherwise PROTECT FKs balk.
        deletions = [
            (StudentCourseEnrollmentRecord, "enrollments"),
            (StudentCreditBucketRecord, "credit buckets"),
            (StudentIdentityRecord, "student identities"),
            (RequirementCourseRecord, "requirement-course links"),
            (RequirementRuleRecord, "requirement rules"),
            (GraduationRequirementRecord, "graduation requirements"),
            (CourseOfferingRecord, "historical offerings"),
            (ReviewRecord, "reviews"),
            (GradeDistributionRecord, "grade rows"),
            (CourseRecord, "courses"),
            (TeacherRecord, "teachers"),
            (StudentRecord, "students"),
        ]
        for model, label in deletions:
            n = model.objects.count()
            model.objects.all().delete()
            if n:
                self.stdout.write(self.style.WARNING(f"  reset: removed {n} {label}"))
        # Drop only the demo Django users (don't nuke real admins).
        demo_usernames = list(STUDENT_IDENTITIES.keys()) + [t["email"] for t in TEACHERS]
        n = User.objects.filter(username__in=demo_usernames).count()
        User.objects.filter(username__in=demo_usernames).delete()
        if n:
            self.stdout.write(self.style.WARNING(f"  reset: removed {n} demo users"))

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
        self,
        teacher_lookup: dict[str, TeacherRecord],
        *,
        repoint: bool = True,
    ) -> dict[str, CourseRecord]:
        """Ensure the real demo courses exist; never overwrite the importer.

        ``COURSES`` carries a snapshot of real catalog rows so the demo
        works on an empty database. When ``import_data`` already
        populated a code, the scraped row is the source of truth and is
        left untouched — except the two ``TEACHER_OWNED_COURSES``, whose
        instructor is deliberately re-pointed at the demo teacher so
        UC-18 is demoable.

        The re-point runs only when ``repoint`` is set (fresh DB or a
        --force reseed). On a redeploy it is skipped so an instructor a
        teacher/admin re-assigned through the app is not reverted (F03).
        """
        created_count = 0
        lookup: dict[str, CourseRecord] = {}
        for data in COURSES:
            record, created = CourseRecord.objects.get_or_create(
                code=data["code"],
                defaults={
                    "name": data["name"],
                    "credits": data["credits"],
                    "category": data["category"],
                    "prereq_codes": data["prereqs"],
                    "timeslots": data["slots"],
                },
            )
            lookup[data["code"]] = record
            if created:
                created_count += 1

        overridden = 0
        if repoint:
            for code, teacher_email in TEACHER_OWNED_COURSES.items():
                record = lookup.get(code)
                teacher = teacher_lookup.get(teacher_email)
                if record is None or teacher is None:
                    continue
                if record.teacher_id != teacher.pk:
                    record.teacher = teacher
                    record.save(update_fields=["teacher"])
                    overridden += 1
        self.stdout.write(
            f"  courses: {created_count} created, "
            f"{len(COURSES) - created_count} already imported, "
            f"{overridden} re-pointed at the demo teacher"
        )
        return lookup

    def _seed_students(self) -> dict[str, StudentRecord]:
        created_count = 0
        lookup: dict[str, StudentRecord] = {}
        for data in STUDENTS:
            record, created = StudentRecord.objects.update_or_create(
                student_id=data["student_id"],
                defaults={
                    "name": data["name"],
                    "department": data["department"],
                    "grade": data["grade"],
                },
            )
            lookup[data["student_id"]] = record
            if created:
                created_count += 1
        self.stdout.write(
            f"  students: {created_count} created, {len(STUDENTS) - created_count} updated"
        )
        return lookup

    def _seed_users(
        self,
        student_lookup: dict[str, StudentRecord],
        teacher_lookup: dict[str, TeacherRecord],
    ) -> None:
        """Create Django ``User`` rows for every student and teacher.

        Username convention:
          - Student: ``username = student_id``, ``email = "<sid>@ntnu.edu.tw"``
          - Teacher: ``username = teacher_email`` (the existing TeacherRecord
            email), ``email = teacher_email``

        Password for every demo account is ``_DEMO_PASSWORD``. The downstream
        views read ``request.user.username`` and resolve it to the matching
        ``StudentRecord.student_id`` / ``TeacherRecord.email``.
        """
        created = 0
        for student in student_lookup.values():
            user, was_new = User.objects.update_or_create(
                username=student.student_id,
                defaults={
                    "email": f"{student.student_id}@ntnu.edu.tw",
                    "first_name": student.name,
                    "is_active": True,
                    "is_staff": False,
                },
            )
            if was_new or not user.check_password(_DEMO_PASSWORD):
                # Only (re)hash when the account is new or the stored
                # password genuinely differs. This command runs in the
                # deploy preDeployCommand, so re-hashing on every idempotent
                # run changes the password hash on each deploy — which
                # rotates every user's session auth hash and silently logs
                # all logged-in users out (forced re-login on every push).
                user.set_password(_DEMO_PASSWORD)
                user.save(update_fields=["password"])
            created += int(was_new)

        for teacher in teacher_lookup.values():
            user, was_new = User.objects.update_or_create(
                username=teacher.email,
                defaults={
                    "email": teacher.email,
                    "first_name": teacher.name,
                    "is_active": True,
                    # The teacher role is NOT Django's staff bit: /teacher/*
                    # authorises on TeacherRecord (TeacherOnlyMixin). Seeding
                    # is_staff here would hand a Django Admin session to the
                    # demo credential printed on the login page, and this
                    # write also demotes accounts seeded before that fix.
                    "is_staff": False,
                },
            )
            if was_new or not user.check_password(_DEMO_PASSWORD):
                # Only (re)hash when the account is new or the stored
                # password genuinely differs. This command runs in the
                # deploy preDeployCommand, so re-hashing on every idempotent
                # run changes the password hash on each deploy — which
                # rotates every user's session auth hash and silently logs
                # all logged-in users out (forced re-login on every push).
                user.set_password(_DEMO_PASSWORD)
                user.save(update_fields=["password"])
            created += int(was_new)

        # Administrator account — the 系統管理員 actor operates through
        # Django Admin (catalog maintenance, grad-rule editing, review
        # moderation). The superuser password is NEVER hardcoded: it is
        # read from DJANGO_ADMIN_PASSWORD and has no default. Without that
        # env var the account exists but carries an unusable password, so
        # the publicly-known demo credential can never log in as superuser.
        admin_password = os.environ.get("DJANGO_ADMIN_PASSWORD")
        admin_user, admin_new = User.objects.update_or_create(
            username="admin",
            defaults={
                "email": "admin@ntnu.edu.tw",
                "first_name": "系統管理員",
                "is_active": True,
                "is_staff": True,
                "is_superuser": True,
            },
        )
        # Publicly-known credentials that must never remain the superuser
        # password: the current demo login and the historical hardcoded
        # value that older deploys shipped with (admin / demo1234).
        _known_public_passwords = {_DEMO_PASSWORD, "demo1234"}
        if admin_password:
            # Apply the configured password on first creation. On re-seed we
            # must NOT clobber a password the administrator later rotated by
            # hand (a genuine rotation matches none of the known-public
            # values). We MUST, however, overwrite any still-present public
            # credential or unusable hash, so a site previously seeded with
            # admin / demo1234 cannot keep it as a superuser backdoor once
            # DJANGO_ADMIN_PASSWORD is configured.
            needs_password = (
                admin_new
                or not admin_user.has_usable_password()
                or any(
                    admin_user.check_password(known)
                    for known in _known_public_passwords
                )
            )
            if needs_password:
                admin_user.set_password(admin_password)
                admin_user.save(update_fields=["password"])
        else:
            # No password configured: do not ship a loginable superuser.
            # Guard the write so re-seeding keeps the hash stable (an
            # unusable password re-randomizes on every set_unusable_password
            # call otherwise) and so a password set out of band is left
            # untouched.
            if admin_new or admin_user.has_usable_password():
                admin_user.set_unusable_password()
                admin_user.save(update_fields=["password"])
            self.stderr.write(
                "  warning: DJANGO_ADMIN_PASSWORD not set; skipping superuser "
                "login setup ('admin' has no usable password)"
            )
        created += int(admin_new)

        self.stdout.write(
            f"  users: {created} created, {User.objects.count() - created} existing"
        )

    def _import_real_major(
        self,
    ) -> GraduationRequirementRecord:
        """Import the real CSIE 課程架構 from the committed JSON dump.

        The demo students' MAJOR identity is the real
        資訊工程學系課程架構(115) (scraped from courseap2), not a
        hand-written rule tree. Reading from the parsed JSON keeps this
        path offline and free of PDF dependencies wherever seed runs.
        """
        import json
        from pathlib import Path

        from django.conf import settings

        from apps.graduation.services import import_structure_entry

        json_path = Path(settings.BASE_DIR) / STRUCTURES_JSON
        entries = json.loads(json_path.read_text(encoding="utf-8"))
        entry = next(
            e for e in entries
            if f"{e['dept_code']}-{e['sst']}-{e['year']}" == REAL_MAJOR_CODE
        )
        summary = import_structure_entry(
            entry["parsed"],
            dept_code=entry["dept_code"], sst=entry["sst"], year=entry["year"],
        )
        self.stdout.write(
            f"  real major: {summary['code']} 「{summary['name']}」 "
            f"({summary['linked']} course links, "
            f"{len(summary['missing'])} codes not in this catalog)"
        )
        return GraduationRequirementRecord.objects.get(code=REAL_MAJOR_CODE)

    def _seed_graduation_requirements(
        self, course_lookup: dict[str, CourseRecord],
    ) -> dict[str, GraduationRequirementRecord]:
        """Import the real major + seed the demo programs."""
        from apps.graduation.services import program_bucket_key

        lookup_real: dict[str, GraduationRequirementRecord] = {
            REAL_MAJOR_CODE: self._import_real_major(),
        }
        type_map = {
            "major": GraduationRequirementRecord.IdentityType.MAJOR,
            "double_major": GraduationRequirementRecord.IdentityType.DOUBLE_MAJOR,
            "minor": GraduationRequirementRecord.IdentityType.MINOR,
            "program": GraduationRequirementRecord.IdentityType.PROGRAM,
        }
        lookup: dict[str, GraduationRequirementRecord] = dict(lookup_real)
        rule_count = 0
        link_count = 0
        for data in GRADUATION_REQUIREMENTS:
            requirement, _ = GraduationRequirementRecord.objects.update_or_create(
                code=data["code"],
                defaults={
                    "identity_type": type_map[data["type"]],
                    "name": data["name"],
                    "academic_year": data["academic_year"],
                    "total_required_credits": data["total_credits"],
                },
            )
            lookup[data["code"]] = requirement

            # Re-build rules per run so changes to the data table propagate
            # (CreditRule is stateless, idempotent on identity (code, name)).
            # Stale rules from earlier seed generations (e.g. the old
            # CSIE/MATH/GE prefixes) are pruned so the dashboard doesn't
            # show categories nothing can ever fill.
            seeded_rule_names = [r["name"] for r in data["rules"]]
            (
                RequirementRuleRecord.objects
                .filter(requirement=requirement)
                .exclude(name__in=seeded_rule_names)
                .delete()
            )
            for rule_data in data["rules"]:
                # F30: a 學程 rule must not key its bucket on a plain letter
                # prefix (e.g. "CSC") shared with the 系選修 rule, or every
                # 系選修 CSC credit would flood the 學程 progress ring. Give
                # program buckets a 學程-specific isolation key so only
                # courses linked to the 學程 accrue into them.
                code_prefix = rule_data["code_prefix"]
                if requirement.identity_type == (
                    GraduationRequirementRecord.IdentityType.PROGRAM
                ):
                    code_prefix = program_bucket_key(code_prefix, data["code"])
                rule, _ = RequirementRuleRecord.objects.update_or_create(
                    requirement=requirement,
                    name=rule_data["name"],
                    defaults={
                        "code_prefix": code_prefix,
                        "min_credits": rule_data["min_credits"],
                    },
                )
                rule_count += 1
                # Link courses (UI display only; credit accumulation goes by
                # code_prefix on the rule).
                for course_code, is_required in rule_data["courses"]:
                    course = course_lookup.get(course_code)
                    if course is None:
                        continue
                    RequirementCourseRecord.objects.update_or_create(
                        rule=rule,
                        course=course,
                        defaults={"is_required": is_required},
                    )
                    link_count += 1

        self.stdout.write(
            f"  graduation: {len(lookup)} requirements, "
            f"{rule_count} rules, {link_count} course links"
        )
        return lookup

    def _seed_student_identities(
        self,
        student_lookup: dict[str, StudentRecord],
        requirement_lookup: dict[str, GraduationRequirementRecord],
    ) -> None:
        """Join each student to one or more graduation requirements."""
        created = 0
        for student_id, requirement_codes in STUDENT_IDENTITIES.items():
            student = student_lookup.get(student_id)
            if student is None:
                continue
            for code in requirement_codes:
                requirement = requirement_lookup.get(code)
                if requirement is None:
                    continue
                _, was_new = StudentIdentityRecord.objects.update_or_create(
                    student=student,
                    requirement=requirement,
                )
                created += int(was_new)
        self.stdout.write(f"  identities: {created} created")

    def _sync_credit_buckets(
        self, student_lookup: dict[str, StudentRecord],
    ) -> None:
        """Derive earned-credit buckets from the completed timeline.

        Reuses the same service the 修課紀錄 page calls, so seeded
        numbers can never drift from the enrollment rows they're
        supposed to summarize.
        """
        from apps.graduation.services import (
            sync_credit_buckets_from_completions,
        )

        for student in student_lookup.values():
            sync_credit_buckets_from_completions(student)
        self.stdout.write(
            f"  credit buckets: {StudentCreditBucketRecord.objects.count()} "
            f"derived from completed enrollments"
        )

    def _cleanup_legacy_demo(self) -> None:
        """Drop the pre-v2 invented demo catalog and its referencing rows.

        Idempotent: a database that never saw the fake CSIE*/MATH*/GETW*
        codes is a no-op. PROTECT FKs (enrollments, requirement links)
        are removed before the course rows.
        """
        # The hand-written CSIE major rule tree is superseded by the real
        # imported 課程架構; drop it (identities first — PROTECT FK).
        legacy_major = GraduationRequirementRecord.objects.filter(
            code=LEGACY_MAJOR_CODE,
        )
        if legacy_major.exists():
            StudentIdentityRecord.objects.filter(
                requirement__code=LEGACY_MAJOR_CODE,
            ).delete()
            legacy_major.delete()
            self.stdout.write(self.style.WARNING(
                f"  legacy cleanup: removed the hand-written "
                f"{LEGACY_MAJOR_CODE} rule tree"
            ))

        legacy_courses = CourseRecord.objects.filter(code__in=LEGACY_DEMO_CODES)
        if not legacy_courses.exists():
            return
        removed = 0
        for model, filter_kwargs in [
            (StudentCourseEnrollmentRecord, {"course__code__in": LEGACY_DEMO_CODES}),
            (RequirementCourseRecord, {"course__code__in": LEGACY_DEMO_CODES}),
            (CourseOfferingRecord, {"course__code__in": LEGACY_DEMO_CODES}),
            (ReviewRecord, {"course__code__in": LEGACY_DEMO_CODES}),
            (GradeDistributionRecord, {"course__code__in": LEGACY_DEMO_CODES}),
        ]:
            n, _ = model.objects.filter(**filter_kwargs).delete()
            removed += n
        n, _ = legacy_courses.delete()
        removed += n
        self.stdout.write(
            self.style.WARNING(
                f"  legacy cleanup: removed {removed} rows tied to the old fake demo catalog"
            )
        )

    def _seed_course_offerings(
        self, course_lookup: dict[str, CourseRecord],
    ) -> None:
        """Historical offering rows (which courses ran in which semester)."""
        created = 0
        for code, semesters in COURSE_OFFERINGS:
            course = course_lookup.get(code)
            if course is None:
                continue
            for semester in semesters:
                _, was_new = CourseOfferingRecord.objects.update_or_create(
                    course=course,
                    semester=semester,
                )
                created += int(was_new)
        self.stdout.write(f"  historical offerings: {created} created")

    def _seed_current_offerings(
        self, course_lookup: dict[str, CourseRecord],
    ) -> None:
        """Current-semester ``core.CourseOffering`` rows for the F16 gate.

        The direct-enroll offering gate (``EnrollView._eligibility_gate``)
        asks ``core.CourseOffering`` whether a course runs THIS term, but
        the selectable catalog is ``CourseRecord`` and the historical
        ``COURSE_OFFERINGS`` above populate ``graduation.CourseOfferingRecord``
        (a different table). Without this pass a seeded DB has zero
        ``core.CourseOffering`` rows, so the gate 409s every legitimate
        enroll ("本學期未開課").

        The roster FOLLOWS the configured term. This used to look the
        configured semester string up in ``COURSE_OFFERINGS``, whose
        timelines stop at 114-2, so the first time an operator followed
        the term rollover runbook the seeder produced zero rows and every
        seeded database answered 本學期未開課，無法選課 for every course,
        the exact outage the runbook orders its steps to prevent. What
        the timelines really encode is which HALF of the year a course
        runs in, so we match on the term half and let the year follow the
        configuration: spring courses in a spring term, autumn courses
        (e.g. CSU0013) in an autumn term.

        The half pattern is only a default, and the demo timeline
        overrides it. ``rebase_semester`` shifts every demo enrollment
        onto the configured term regardless of half, so at an autumn term
        the half roster and the demo timeline disagreed and 10 of the
        courses the demo students were sitting in had no offering: the
        student who dropped 演算法 could not add it back (409 本學期未開
        課，無法選課) and it was missing from 批次加課. The point of the
        demo data is that the demo flows work, not that a course is filed
        under a particular half, so the roster gives way: every course the
        rebased timeline seats a student in this term is offered this
        term. Courses nobody is sitting in still follow their half.

        Idempotent: upserts on the (school, year, term, serial_number)
        unique key. ``serial_number`` uses the course code (the demo has
        one section per course); real imports use the scraped 開課序號.
        """
        current_code = current_semester.CODE
        offered_codes = _codes_offered_in_term_half(current_semester.TERM)
        if not offered_codes:
            # 暑修 (term 3) appears in no seeded timeline. An empty
            # current term would make the whole demo un-enrollable, which
            # is worse than an over-generous roster, so fall back to the
            # full catalog and say so rather than seed nothing.
            offered_codes = [code for code, _ in COURSE_OFFERINGS]
            self.stdout.write(
                self.style.WARNING(
                    f"  current offerings ({current_code}): no seeded course "
                    f"has a term-{current_semester.TERM} timeline; seeding the "
                    f"whole catalog so the 當期開課 gate stays enrollable"
                )
            )
        # The demo timeline wins over the half pattern (see above).
        for code in demo_active_codes_this_term():
            if code not in offered_codes:
                offered_codes.append(code)
        created = 0
        for code in offered_codes:
            course = course_lookup.get(code)
            if course is None:
                continue
            teacher_name = course.teacher.name if course.teacher_id else ""
            _, was_new = CourseOffering.objects.update_or_create(
                school=course.school,
                year=current_semester.YEAR,
                term=current_semester.TERM,
                serial_number=course.code,
                defaults={
                    "course_code": course.code,
                    "name": course.name,
                    "department": course.category,
                    "credits": course.credits,
                    "teacher_name": teacher_name,
                    "category": course.category,
                    "capacity": course.capacity,
                    "add_rule": course.add_rule,
                },
            )
            created += int(was_new)
        self.stdout.write(
            f"  current offerings ({current_code}): {created} created"
        )

    def _seed_student_enrollments(
        self,
        student_lookup: dict[str, StudentRecord],
        course_lookup: dict[str, CourseRecord],
    ) -> None:
        """COMPLETED / ENROLLED / PLANNED rows per student.

        Drives:
          - UC-1 ConflictFilter (uses ENROLLED + PLANNED of current student)
          - UC-7 feasibility timeline
          - UC-9 已修課過濾
          - UC-14 EnrollmentSimulator historical-applicant counts

        Every row's semester is re-anchored onto the configured term (see
        ``rebase_semester``), so the demo student is always sitting in
        本學期 rather than in whichever term the table happens to be
        written against.
        """
        status_map = {
            "completed": StudentCourseEnrollmentRecord.Status.COMPLETED,
            "enrolled": StudentCourseEnrollmentRecord.Status.ENROLLED,
            "planned": StudentCourseEnrollmentRecord.Status.PLANNED,
            "dropped": StudentCourseEnrollmentRecord.Status.DROPPED,
        }
        created = 0
        for student_id, rows in STUDENT_ENROLLMENTS.items():
            student = student_lookup.get(student_id)
            if student is None:
                continue
            for semester, course_code, status in rows:
                course = course_lookup.get(course_code)
                if course is None:
                    continue
                grade = "A" if status == "completed" else ""
                credits_earned = course.credits if status == "completed" else None
                _, was_new = StudentCourseEnrollmentRecord.objects.update_or_create(
                    student=student,
                    course=course,
                    semester=rebase_semester(semester),
                    defaults={
                        "status": status_map[status],
                        "grade": grade,
                        "credits_earned": credits_earned,
                    },
                )
                created += int(was_new)
        self.stdout.write(
            f"  enrollments ({current_semester.CODE} timeline): {created} created"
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

    def _bulk_stat_targets(self) -> list[CourseRecord]:
        """Demo-visible course slice that should carry ratings.

        Three deterministic sources, deduped and capped: the curated
        seed list, every course linked on the demo major's 課程架構
        (these drive recommendations and the future-planner tray), and
        the first GE courses by code (空堂推薦 filler). Querysets are
        code-ordered so every run picks the identical slice.
        """
        from apps.graduation.models import RequirementCourseRecord

        targets: dict[int, CourseRecord] = {}

        def absorb(queryset) -> None:
            for course in queryset:
                if len(targets) >= BULK_STAT_TARGET_CAP:
                    return
                targets.setdefault(course.pk, course)

        absorb(
            CourseRecord.objects
            .filter(code__in=[c["code"] for c in COURSES])
            .order_by("code")
        )
        linked_ids = list(
            RequirementCourseRecord.objects
            .filter(rule__requirement__code__startswith="SU47-")
            .values_list("course_id", flat=True)
        )
        absorb(
            CourseRecord.objects.filter(pk__in=linked_ids).order_by("code")
        )
        absorb(
            CourseRecord.objects.filter(category="ge").order_by("code")[:60]
        )
        return list(targets.values())

    def _seed_bulk_demo_stats(self) -> None:
        """Deterministic grade rows + two reviews per target course.

        Idempotent: values are functions of the course code via an MD5
        hash, and rows upsert on their natural keys, so every deploy
        regenerates the exact same data with no duplicates.
        """
        import hashlib

        def fraction(key: str) -> float:
            digest = hashlib.md5(key.encode("utf-8")).digest()
            return int.from_bytes(digest[:4], "big") / 0xFFFFFFFF

        # Heal databases touched by the first bulk pass, which wrote
        # 0-100 integers into the 0-1 fraction field under a bare "113"
        # year (curated and imported rows always use "11X-Y" semesters).
        stale = GradeDistributionRecord.objects.filter(year="113")
        n_stale = stale.count()
        if n_stale:
            stale.delete()
            self.stdout.write(self.style.WARNING(
                f"  bulk demo stats: removed {n_stale} mis-scaled grade rows"
            ))

        grade_created = 0
        review_created = 0
        targets = self._bulk_stat_targets()
        for course in targets:
            # Rates are 0-1 fractions, matching GRADE_DISTRIBUTIONS and
            # every domain/reviews consumer. Courses with curated rows
            # keep them — the bulk pass only fills gaps.
            if not GradeDistributionRecord.objects.filter(course=course).exists():
                a_plus = round(0.08 + fraction(course.code) * 0.52, 2)
                a_rate = round(0.15 + fraction(f"{course.code}:a") * 0.25, 2)
                b_rate = round(0.10 + fraction(f"{course.code}:b") * 0.20, 2)
                c_lower = max(0.0, round(1.0 - a_plus - a_rate - b_rate, 2))
                GradeDistributionRecord.objects.create(
                    course=course,
                    year="113-1",
                    a_plus_rate=a_plus,
                    a_rate=a_rate,
                    b_rate=b_rate,
                    c_or_lower_rate=c_lower,
                )
                grade_created += 1

            for semester, label in (("113-1", "去年"), ("113-2", "上學期")):
                seed_key = f"{course.code}:{semester}"
                body = BULK_REVIEW_BODIES[
                    int(fraction(seed_key) * 1000) % len(BULK_REVIEW_BODIES)
                ]
                rating = 3 + round(fraction(f"{seed_key}:r") * 2)
                _, created = ReviewRecord.objects.update_or_create(
                    course=course,
                    semester=semester,
                    body=body,
                    defaults={
                        "rating": rating,
                        "teaching_quality": 3 + round(
                            fraction(f"{seed_key}:t") * 2,
                        ),
                        "content_depth": 3 + round(
                            fraction(f"{seed_key}:c") * 2,
                        ),
                        "workload": 2 + round(fraction(f"{seed_key}:w") * 3),
                        "grading_sweetness": 2 + round(
                            fraction(f"{seed_key}:g") * 3,
                        ),
                        "helpful": int(fraction(f"{seed_key}:h") * 40),
                        "created_label": label,
                        "sections": {},
                        "is_anonymous": True,
                    },
                )
                review_created += int(created)
        self.stdout.write(
            f"  bulk demo stats: {len(targets)} courses, "
            f"{grade_created} grade rows created, "
            f"{review_created} reviews created"
        )
