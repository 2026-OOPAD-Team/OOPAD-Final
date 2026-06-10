"""Import a NTNU 系所課程架構表 into the graduation rule tables.

Source: the 系所課架查詢 service on courseap2 (see
``tools/scrapers/course_structure.py`` for the endpoint contract), or a
locally downloaded structure PDF via ``--pdf``.

Usage::

    python manage.py import_course_structure --year 115 --dept SU47
    python manage.py import_course_structure --year 115 --dept SU47 \\
        --pdf tests/fixtures/course_struct_su47_115.pdf

Mapping into the flat rule model (``RequirementRuleRecord`` accrues
credits by ``code_prefix``):

- 系必修 → rule with the required courses' common letter prefix (CSU
  for 資工); course links ``is_required=True``.
- 系選修 → rule with the dominant elective prefix that differs from
  the required one (CSC for 資工); links ``is_required=False``. This is
  an approximation — electives sharing the required prefix accrue into
  the required bucket — inherent to prefix-based accrual.
- 校共同必修 → rule on ``--common-prefix`` (default 01UG, the 通識
  code family) as the closest trackable proxy.
- 自由選修 has no trackable prefix and is reported but not imported.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from apps.core.models import CourseRecord
from apps.graduation.models import (
    GraduationRequirementRecord,
    RequirementCourseRecord,
    RequirementRuleRecord,
)
from tools.scrapers.course_structure import (
    CourseStructureScraper,
    parse_structure_pdf,
)

_SST_IDENTITY = {
    "U1": GraduationRequirementRecord.IdentityType.MAJOR,
    "U2": GraduationRequirementRecord.IdentityType.DOUBLE_MAJOR,
    "U3": GraduationRequirementRecord.IdentityType.MINOR,
}
_SST_LABEL = {"U2": "雙主修", "U3": "輔系"}


def _letter_prefix(code: str) -> str:
    letters = []
    for ch in code:
        if ch.isalpha():
            letters.append(ch)
        else:
            break
    return "".join(letters)


class Command(BaseCommand):
    help = "Import a 系所課程架構表 (course structure) as graduation rules."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--year", type=int, required=True,
                            help="適用入學年度, e.g. 115")
        parser.add_argument("--dept", required=True,
                            help="department code on courseap2, e.g. SU47")
        parser.add_argument("--sst", default="U1",
                            help="school system: U1 大學部 / U2 雙主修 / U3 輔系")
        parser.add_argument("--cssgno", default="", help="division number")
        parser.add_argument("--pdf", default="",
                            help="local structure PDF (skips the network fetch)")
        parser.add_argument("--common-prefix", default="01UG",
                            help="code prefix tracking 校共同必修 (default 01UG)")

    @transaction.atomic
    def handle(self, *args: object, **options: object) -> None:
        year: int = options["year"]
        dept: str = options["dept"]
        sst: str = options["sst"]

        if options["pdf"]:
            pdf_path = Path(options["pdf"])
            if not pdf_path.exists():
                raise CommandError(f"PDF not found: {pdf_path}")
            pdf_bytes = pdf_path.read_bytes()
        else:
            scraper = CourseStructureScraper()
            pdf_bytes = scraper.fetch_structure_pdf(
                year, dept, sst=sst, cssgno=options["cssgno"],
            )

        parsed = parse_structure_pdf(pdf_bytes)
        if not parsed["sections"]:
            raise CommandError("no sections parsed — unexpected PDF layout")
        sections = {section["index"]: section for section in parsed["sections"]}
        required_section = sections.get(2)
        elective_section = sections.get(3)
        if required_section is None or required_section["courses"] == []:
            raise CommandError("系必修 section missing or empty — aborting")

        label_suffix = _SST_LABEL.get(sst, "")
        requirement, created = GraduationRequirementRecord.objects.update_or_create(
            code=f"{dept}-{sst}-{year}",
            defaults={
                "identity_type": _SST_IDENTITY.get(
                    sst, GraduationRequirementRecord.IdentityType.MAJOR,
                ),
                "name": (
                    f"{parsed['department_name']}{label_suffix}課程架構({year})"
                ),
                "academic_year": parsed["applicable_year"] or year,
                "total_required_credits": int(
                    parsed["graduation_min_credits"] or 0,
                ),
            },
        )

        required_codes = [c["code"] for c in required_section["courses"]]
        required_prefix = _letter_prefix(required_codes[0])
        for code in required_codes[1:]:
            while required_prefix and not code.startswith(required_prefix):
                required_prefix = required_prefix[:-1]
        if not required_prefix:
            raise CommandError("could not derive a 系必修 code prefix")

        rule_plan: list[tuple[str, str, float, list[dict], bool]] = [
            (
                required_section["name"], required_prefix,
                required_section["min_credits"],
                required_section["courses"], True,
            ),
        ]
        if elective_section and elective_section["courses"]:
            prefix_counts = Counter(
                _letter_prefix(c["code"]) for c in elective_section["courses"]
            )
            prefix_counts.pop(required_prefix, None)
            if prefix_counts:
                elective_prefix = prefix_counts.most_common(1)[0][0]
                rule_plan.append((
                    elective_section["name"], elective_prefix,
                    elective_section["min_credits"],
                    elective_section["courses"], False,
                ))
        common_section = sections.get(1)
        if common_section is not None:
            rule_plan.append((
                common_section["name"], options["common_prefix"],
                common_section["min_credits"], [], False,
            ))

        # Prune rules from earlier imports that are no longer in the plan.
        (
            RequirementRuleRecord.objects
            .filter(requirement=requirement)
            .exclude(name__in=[name for name, *_ in rule_plan])
            .delete()
        )

        linked = 0
        missing: list[str] = []
        for name, prefix, min_credits, courses, is_required in rule_plan:
            rule, _ = RequirementRuleRecord.objects.update_or_create(
                requirement=requirement,
                name=name,
                defaults={
                    "code_prefix": prefix,
                    "min_credits": int(min_credits),
                },
            )
            for course_data in courses:
                course = CourseRecord.objects.filter(
                    code=course_data["code"],
                ).first()
                if course is None:
                    missing.append(course_data["code"])
                    continue
                RequirementCourseRecord.objects.update_or_create(
                    rule=rule,
                    course=course,
                    defaults={"is_required": is_required},
                )
                linked += 1

        free_section = sections.get(4)
        self.stdout.write(self.style.SUCCESS(
            f"{'created' if created else 'updated'} {requirement.code} "
            f"「{requirement.name}」 ({len(rule_plan)} rules, {linked} course "
            f"links)"
        ))
        for name, prefix, min_credits, courses, _req in rule_plan:
            self.stdout.write(
                f"  rule 「{name}」 prefix={prefix} min={min_credits} "
                f"courses={len(courses)}"
            )
        if free_section is not None:
            self.stdout.write(
                f"  skipped 「{free_section['name']}」"
                f" {free_section['min_credits']} 學分 — no trackable code "
                f"prefix (free electives)"
            )
        if missing:
            self.stdout.write(self.style.WARNING(
                f"  {len(missing)} codes not in the catalog (run import_data "
                f"first): {', '.join(sorted(set(missing)))}"
            ))
