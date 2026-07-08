"""Import NTNU 系所課程架構表 into the graduation rule tables.

Source: the 系所課架查詢 service on courseap2 (see
``tools/scrapers/course_structure.py`` for the endpoint contract), a
locally downloaded structure PDF, or the committed JSON dump.

Usage::

    # one department, live fetch
    python manage.py import_course_structure --year 115 --dept SU47

    # one department, offline PDF
    python manage.py import_course_structure --year 115 --dept SU47 \\
        --pdf tests/fixtures/course_struct_su47_115.pdf

    # scrape EVERY department (U1/U2/U3 where offered) into a JSON dump
    python manage.py import_course_structure --year 115 --scrape-all \\
        --out data/course_structures_115.json

    # bulk-import the dump (offline; used by the Railway preDeploy)
    python manage.py import_course_structure --from-json \\
        data/course_structures_115.json

Rule-model mapping and its prefix-accrual approximations are documented
on ``apps.graduation.services.import_structure_entry``.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from apps.graduation.models import GraduationRequirementRecord
from apps.graduation.services import import_structure_entry
from tools.scrapers.course_structure import (
    CourseStructureScraper,
    parse_structure_pdf,
)

_BULK_SSTS = ("U1", "U2", "U3")


class Command(BaseCommand):
    help = "Import 系所課程架構表 (course structures) as graduation rules."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--year", type=int, default=0,
                            help="適用入學年度, e.g. 115")
        parser.add_argument("--dept", default="",
                            help="department code on courseap2, e.g. SU47")
        parser.add_argument("--sst", default="U1",
                            help="school system: U1 大學部 / U2 雙主修 / U3 輔系")
        parser.add_argument("--cssgno", default="", help="division number")
        parser.add_argument("--pdf", default="",
                            help="local structure PDF (skips the network fetch)")
        parser.add_argument("--from-json", dest="from_json", default="",
                            help="bulk-import a JSON dump produced by --scrape-all")
        parser.add_argument("--scrape-all", dest="scrape_all",
                            action="store_true",
                            help="fetch + parse every department into --out")
        parser.add_argument("--out", default="data/course_structures_115.json",
                            help="output path for --scrape-all")
        parser.add_argument("--delay", type=float, default=0.4,
                            help="seconds between requests in --scrape-all")
        parser.add_argument("--common-prefix", default="01UG",
                            help="code prefix tracking 校共同必修 (default 01UG)")
        parser.add_argument("--force", action="store_true",
                            help=(
                                "Re-import structures whose requirement "
                                "already exists. Without this, existing "
                                "requirements are left untouched so a "
                                "redeploy never reverts manual grad-rule "
                                "edits (F03)."
                            ))

    def handle(self, *args: object, **options: object) -> None:
        if options["scrape_all"]:
            if not options["year"]:
                raise CommandError("--scrape-all requires --year")
            self._scrape_all(options)
            return
        if options["from_json"]:
            self._import_json(options)
            return
        if not options["year"] or not options["dept"]:
            raise CommandError("single-department mode requires --year and --dept")
        self._import_single(options)

    # ------------------------------------------------------------------
    # modes
    # ------------------------------------------------------------------

    @transaction.atomic
    def _import_single(self, options: dict) -> None:
        if options["pdf"]:
            pdf_path = Path(options["pdf"])
            if not pdf_path.exists():
                raise CommandError(f"PDF not found: {pdf_path}")
            pdf_bytes = pdf_path.read_bytes()
        else:
            scraper = CourseStructureScraper()
            pdf_bytes = scraper.fetch_structure_pdf(
                options["year"], options["dept"],
                sst=options["sst"], cssgno=options["cssgno"],
            )

        parsed = parse_structure_pdf(pdf_bytes)
        try:
            summary = import_structure_entry(
                parsed,
                dept_code=options["dept"], sst=options["sst"],
                year=options["year"], common_prefix=options["common_prefix"],
            )
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self._print_summary(summary)

    def _import_json(self, options: dict) -> None:
        json_path = Path(options["from_json"])
        if not json_path.exists():
            raise CommandError(f"JSON dump not found: {json_path}")
        entries = json.loads(json_path.read_text(encoding="utf-8"))
        force: bool = bool(options.get("force"))

        imported = 0
        skipped: list[tuple[str, str]] = []
        skipped_existing = 0
        total_linked = 0
        total_missing: set[str] = set()
        for entry in entries:
            label = f"{entry['dept_code']}-{entry['sst']}-{entry['year']}"
            # Deploy safety (F03): skip entries whose requirement already
            # exists so a redeploy never overwrites manual grad-rule edits.
            # A first deploy (empty table) still imports everything; the
            # requirement code mirrors import_structure_entry's format.
            code = label
            cssgno = entry.get("cssgno", "")
            if cssgno:
                code = f"{code}-{cssgno[:8]}"
            if not force and GraduationRequirementRecord.objects.filter(
                code=code,
            ).exists():
                skipped_existing += 1
                continue
            try:
                with transaction.atomic():
                    summary = import_structure_entry(
                        entry["parsed"],
                        dept_code=entry["dept_code"], sst=entry["sst"],
                        year=entry["year"],
                        cssgno=entry.get("cssgno", ""),
                        common_prefix=options["common_prefix"],
                    )
            except ValueError as exc:
                skipped.append((label, str(exc)))
                continue
            imported += 1
            total_linked += summary["linked"]
            total_missing.update(summary["missing"])

        self.stdout.write(self.style.SUCCESS(
            f"imported {imported}/{len(entries)} structures "
            f"({total_linked} course links)"
        ))
        if skipped_existing:
            self.stdout.write(
                f"  skipped {skipped_existing} structures already present "
                f"(pass --force to re-import)"
            )
        if skipped:
            self.stdout.write(self.style.WARNING(
                f"  skipped {len(skipped)} structures with atypical layouts:"
            ))
            for label, reason in skipped[:20]:
                self.stdout.write(f"    {label}: {reason}")
            if len(skipped) > 20:
                self.stdout.write(f"    ... and {len(skipped) - 20} more")
        if total_missing:
            self.stdout.write(self.style.WARNING(
                f"  {len(total_missing)} distinct codes not in the catalog "
                f"(115 學年新課等; reported, not linked)"
            ))

    def _scrape_all(self, options: dict) -> None:
        year: int = options["year"]
        delay: float = options["delay"]
        scraper = CourseStructureScraper()
        departments = scraper.list_departments(year)
        self.stdout.write(f"{len(departments)} departments for year {year}")

        entries: list[dict] = []
        failures: list[str] = []
        for index, (dept_code, dept_name) in enumerate(departments, start=1):
            time.sleep(delay)
            try:
                ssts = {
                    code for code, _ in scraper.list_school_systems(
                        year, dept_code,
                    )
                }
            except Exception as exc:
                failures.append(f"{dept_code} getUMD: {exc}")
                continue
            for sst in _BULK_SSTS:
                if sst not in ssts:
                    continue
                # Multi-division departments publish one table per 組別;
                # the division-less PDF interleaves them and is useless.
                time.sleep(delay)
                try:
                    divisions = scraper.list_divisions(year, dept_code, sst)
                except Exception as exc:
                    failures.append(f"{dept_code}/{sst} getCssg: {exc}")
                    continue
                for cssgno, _division in divisions or [("", "")]:
                    time.sleep(delay)
                    label = f"{dept_code}/{sst}" + (
                        f"/{cssgno[:8]}" if cssgno else ""
                    )
                    try:
                        pdf_bytes = scraper.fetch_structure_pdf(
                            year, dept_code, sst=sst, cssgno=cssgno,
                        )
                        parsed = parse_structure_pdf(pdf_bytes)
                    except Exception as exc:
                        failures.append(f"{label}: {exc}")
                        continue
                    if not parsed["sections"]:
                        failures.append(f"{label}: no sections parsed")
                        continue
                    entries.append({
                        "dept_code": dept_code,
                        "dept_name": dept_name,
                        "sst": sst,
                        "cssgno": cssgno,
                        "year": year,
                        "parsed": parsed,
                    })
            if index % 10 == 0:
                self.stdout.write(
                    f"  ... {index}/{len(departments)} departments, "
                    f"{len(entries)} structures so far"
                )

        out_path = Path(options["out"])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(entries, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        self.stdout.write(self.style.SUCCESS(
            f"wrote {len(entries)} structures to {out_path} "
            f"({out_path.stat().st_size // 1024} KB)"
        ))
        if failures:
            self.stdout.write(self.style.WARNING(
                f"  {len(failures)} fetch/parse failures:"
            ))
            for failure in failures[:30]:
                self.stdout.write(f"    {failure}")
            if len(failures) > 30:
                self.stdout.write(f"    ... and {len(failures) - 30} more")

    # ------------------------------------------------------------------

    def _print_summary(self, summary: dict) -> None:
        self.stdout.write(self.style.SUCCESS(
            f"{'created' if summary['created'] else 'updated'} "
            f"{summary['code']} 「{summary['name']}」 "
            f"({len(summary['rules'])} rules, {summary['linked']} course links)"
        ))
        for name, prefix, min_credits, course_count in summary["rules"]:
            self.stdout.write(
                f"  rule 「{name}」 prefix={prefix} min={min_credits} "
                f"courses={course_count}"
            )
        if summary["skipped_free"]:
            self.stdout.write(
                f"  skipped 「{summary['skipped_free']}」 — no trackable code "
                f"prefix (free electives)"
            )
        if summary["missing"]:
            self.stdout.write(self.style.WARNING(
                f"  {len(summary['missing'])} codes not in the catalog (run "
                f"import_data first): {', '.join(summary['missing'])}"
            ))
