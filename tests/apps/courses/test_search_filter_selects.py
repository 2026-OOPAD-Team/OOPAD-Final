"""UC-1 search filter dropdowns (系所/類型/學分/評分/A+率/負擔/學校).

The fixed chip row became category dropdowns: every filter is a real
``<select name=...>`` that submits the GET form, and the option lists
for 系所 / 學分 / 學校 derive from the live catalog.
"""
from __future__ import annotations

import pytest
from django.test import Client

from apps.core.models import CourseOffering, CourseRecord, TeacherRecord

pytestmark = pytest.mark.django_db


def _teacher(department: str = "CSIE") -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林教授", email=f"{department.lower()}@example.edu",
        department=department, title="教授",
    )


def _course(teacher, code, name, *, category="elective", credits=3,
            school="ntnu") -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=name, credits=credits, teacher=teacher,
        category=category, school=school,
        timeslots=[{"day": 1, "period": 3}], capacity=40,
    )


def _offering(course: CourseRecord, department: str) -> CourseOffering:
    # serial_number is unique per (school, year, term); reuse the course
    # code so multiple offerings can coexist in one test.
    return CourseOffering.objects.create(
        school=course.school, year=113, term=1, serial_number=course.code,
        course_code=course.code, name=course.name,
        department=department, credits=course.credits, category="course",
    )


def test_filter_row_renders_named_selects() -> None:
    _course(_teacher(), "CSIE2110", "資料結構")
    content = Client().get("/search/").content.decode()
    for name in (
        "department", "category", "credits",
        "min_rating", "min_a_plus_pct", "max_workload", "school",
    ):
        assert f'<select name="{name}"' in content
    assert "不限" in content
    # The old chip row is gone.
    assert "data-filter-type" not in content


def test_category_filter_matches_domain_category() -> None:
    teacher = _teacher()
    _course(teacher, "CSIE2110", "資料結構", category="required")
    _course(teacher, "GEAI1001", "藝術與生活", category="ge")
    response = Client().get("/search/?category=ge")
    codes = {c.code for c in response.context["results"]}
    assert codes == {"GEAI1001"}


def test_category_common_maps_to_offering_department() -> None:
    teacher = _teacher()
    common = _course(teacher, "00UE001", "教育概論", category="elective")
    _course(teacher, "CSIE2110", "資料結構", category="elective")
    _offering(common, "共同科")
    response = Client().get("/search/?category=common")
    codes = {c.code for c in response.context["results"]}
    assert codes == {"00UE001"}


def test_school_filter_uses_record_partition() -> None:
    teacher = _teacher()
    _course(teacher, "CSIE2110", "資料結構", school="ntnu")
    _course(teacher, "EE1001", "電路學", school="ntu")
    response = Client().get("/search/?school=ntu")
    codes = {c.code for c in response.context["results"]}
    assert codes == {"EE1001"}
    # Both schools appear as options, mapped to display names.
    content = response.content.decode()
    assert "台師大" in content
    assert "台大" in content


def test_department_and_credit_options_derive_from_catalog() -> None:
    teacher = _teacher("資工系")
    ds = _course(teacher, "CSIE2110", "資料結構", credits=3)
    _course(teacher, "CSIE1000", "計概", credits=2)
    _offering(ds, "資工系")
    content = Client().get("/search/").content.decode()
    assert "資工系" in content
    assert "2 學分" in content
    assert "3 學分" in content


def test_unknown_category_value_passes_through() -> None:
    _course(_teacher(), "CSIE2110", "資料結構")
    response = Client().get("/search/?category=nonsense")
    assert response.status_code == 200
    assert response.context["total_count"] == 1


def test_cross_school_options_and_filters() -> None:
    """NTNU's catalog stores 台大/台科大 cross-registration rows as 校際
    departments under school="ntnu". The 學校 dropdown must surface them
    as 台大（跨校）/ 台科大（跨校） and the filter must partition on the
    校際 department, with 台師大 excluding those mirror rows."""
    teacher = _teacher()
    own = _course(teacher, "CSU0018", "演算法")
    ntu = _course(teacher, "NTU0001", "機器學習（臺大）")
    ntust = _course(teacher, "TST0001", "嵌入式系統（臺科）")
    _offering(own, "資工系（學）")
    _offering(ntu, "校際臺大（學）")
    _offering(ntust, "校際臺科大（碩）")

    content = Client().get("/search/").content.decode()
    assert "台大（跨校）" in content
    assert "台科大（跨校）" in content

    cross_ntu = Client().get("/search/?school=cross-ntu")
    assert {c.code for c in cross_ntu.context["results"]} == {"NTU0001"}

    cross_ntust = Client().get("/search/?school=cross-ntust")
    assert {c.code for c in cross_ntust.context["results"]} == {"TST0001"}

    own_school = Client().get("/search/?school=ntnu")
    assert {c.code for c in own_school.context["results"]} == {"CSU0018"}


def test_cross_school_options_absent_without_cross_departments() -> None:
    _course(_teacher(), "CSIE2110", "資料結構")
    content = Client().get("/search/").content.decode()
    assert "台大（跨校）" not in content
    assert "台科大（跨校）" not in content
