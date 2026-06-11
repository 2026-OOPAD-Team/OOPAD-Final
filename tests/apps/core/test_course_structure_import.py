"""課架查詢 pipeline — PDF parser + import_course_structure command.

The fixture is the real CSIE structure-table PDF fetched from
``CourseStructReportCtrl`` (year=115, deptCode=SU47, sst=U1).
"""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from django.core.management import call_command

from apps.core.models import CourseRecord
from apps.graduation.models import (
    GraduationRequirementRecord,
    RequirementCourseRecord,
    RequirementRuleRecord,
)
from tools.scrapers.course_structure import parse_structure_pdf

FIXTURE = Path(__file__).resolve().parents[2] / (
    "fixtures/course_struct_su47_115.pdf"
)


def test_parser_extracts_sections_and_courses() -> None:
    parsed = parse_structure_pdf(FIXTURE.read_bytes())

    assert parsed["department_name"] == "資訊工程學系"
    assert parsed["applicable_year"] == 115
    assert parsed["graduation_min_credits"] == 128.0

    sections = {s["index"]: s for s in parsed["sections"]}
    assert sections[1]["min_credits"] == 32.0
    assert sections[2]["min_credits"] == 15.0
    assert sections[3]["min_credits"] == 54.0
    assert sections[4]["min_credits"] == 27.0

    required = [c["code"] for c in sections[2]["courses"]]
    assert required == ["CSU0001", "CSU0002", "CSU0013", "CSU0018", "CSU0029"]

    electives = {c["code"]: c for c in sections[3]["courses"]}
    assert "CSC0005" in electives  # 物件導向分析與設計
    assert electives["MAU0178"]["credits"] == 4.0
    assert electives["MAU0178"]["group"] == "微積分甲"
    assert electives["CSC9002"]["group"] == "系自由選修"


@pytest.mark.django_db
class TestImportCommand:
    def _seed_partial_catalog(self) -> None:
        for code, name in [
            ("CSU0001", "程式設計（一）"), ("CSU0002", "程式設計（二）"),
            ("CSU0013", "資料結構"), ("CSU0018", "演算法"),
            ("CSU0029", "計算機結構"),
            ("CSC0005", "物件導向分析與設計"), ("MAU0178", "微積分甲（一）"),
        ]:
            CourseRecord.objects.create(
                code=code, name=name, credits=3, category="required",
                timeslots=[],
            )

    def _run(self, **extra) -> str:
        out = io.StringIO()
        call_command(
            "import_course_structure",
            "--year", "115", "--dept", "SU47", "--pdf", str(FIXTURE),
            stdout=out, **extra,
        )
        return out.getvalue()

    def test_import_creates_requirement_rules_and_links(self) -> None:
        self._seed_partial_catalog()
        output = self._run()

        requirement = GraduationRequirementRecord.objects.get(code="SU47-U1-115")
        # Clean display name: type label and 課程架構 boilerplate live in
        # the UI, not the stored name (the dropdown renders 主修｜<name>).
        assert requirement.name == "資訊工程學系（115）"
        assert requirement.identity_type == (
            GraduationRequirementRecord.IdentityType.MAJOR
        )
        assert requirement.total_required_credits == 128

        rules = {
            r.name: r
            for r in RequirementRuleRecord.objects.filter(requirement=requirement)
        }
        assert rules["系必修課程"].code_prefix == "CSU"
        assert rules["系必修課程"].min_credits == 15
        assert rules["系選修課程"].code_prefix == "CSC"
        assert rules["系選修課程"].min_credits == 54
        assert rules["校共同必修"].code_prefix == "01UG"
        assert rules["校共同必修"].min_credits == 32

        required_links = RequirementCourseRecord.objects.filter(
            rule=rules["系必修課程"], is_required=True,
        )
        assert required_links.count() == 5
        elective_links = RequirementCourseRecord.objects.filter(
            rule=rules["系選修課程"],
        )
        # Only the two elective codes present in the catalog get linked.
        assert {
            link.course.code for link in elective_links
        } == {"CSC0005", "MAU0178"}

        # Codes absent from the catalog are reported, not silently dropped.
        assert "not in the catalog" in output
        assert "CSU0011" in output

    def test_u2_name_drops_duplicated_type_suffix(self) -> None:
        """courseap2 titles U2/U3 structures with the type word already
        in the department name; the old builder appended it again plus
        課程架構 boilerplate, so the 設定身分別 dropdown read
        雙主修｜體育與運動科學系雙主修雙主修課程架構(115) (tester
        report). The stored name is now just 系所（學年）."""
        from apps.graduation.services import import_structure_entry

        parsed = {
            "department_name": "體育與運動科學系雙主修",
            "applicable_year": 115,
            "graduation_min_credits": 30,
            "division_name": "",
            "sections": [{
                "name": "必修課程",
                "min_credits": 20,
                "courses": [{"code": "PEU0001", "name": "體育課", "credits": 2}],
            }],
        }
        import_structure_entry(parsed, dept_code="PE01", sst="U2", year=115)
        requirement = GraduationRequirementRecord.objects.get(code="PE01-U2-115")
        assert requirement.name == "體育與運動科學系（115）"
        assert requirement.identity_type == (
            GraduationRequirementRecord.IdentityType.DOUBLE_MAJOR
        )

    def test_division_scoped_name_keeps_division(self) -> None:
        """Division-level structures stay distinguishable in the
        dropdown: the 組別 name (or the cssgno fallback) rides in the
        display name."""
        from apps.graduation.services import import_structure_entry

        parsed = {
            "department_name": "特殊教育學系",
            "applicable_year": 115,
            "graduation_min_credits": 40,
            "division_name": "身心障礙組",
            "sections": [{
                "name": "必修課程",
                "min_credits": 30,
                "courses": [{"code": "SPU0001", "name": "特教課", "credits": 2}],
            }],
        }
        import_structure_entry(
            parsed, dept_code="SP01", sst="U1", year=115, cssgno="01",
        )
        requirement = GraduationRequirementRecord.objects.get(
            code="SP01-U1-115-01",
        )
        assert requirement.name == "特殊教育學系（身心障礙組・115）"

        parsed["division_name"] = ""
        import_structure_entry(
            parsed, dept_code="SP01", sst="U1", year=115, cssgno="02",
        )
        fallback = GraduationRequirementRecord.objects.get(
            code="SP01-U1-115-02",
        )
        assert fallback.name == "特殊教育學系（02 組・115）"

    def test_import_is_idempotent(self) -> None:
        self._seed_partial_catalog()
        self._run()
        first = (
            RequirementRuleRecord.objects.count(),
            RequirementCourseRecord.objects.count(),
        )
        self._run()
        assert first == (
            RequirementRuleRecord.objects.count(),
            RequirementCourseRecord.objects.count(),
        )
        assert GraduationRequirementRecord.objects.count() == 1

    def test_minor_school_system_maps_identity_type(self) -> None:
        self._seed_partial_catalog()
        self._run(sst="U3")
        requirement = GraduationRequirementRecord.objects.get(code="SU47-U3-115")
        assert requirement.identity_type == (
            GraduationRequirementRecord.IdentityType.MINOR
        )
        # The type label lives on identity_type (the UI renders 輔系｜
        # in front); the stored name stays clean.
        assert requirement.name == "資訊工程學系（115）"
