"""NTNU 系所課程架構表 (course structure) scraper + PDF parser.

Data source: https://courseap2.itc.ntnu.edu.tw/acadmOpenCourse/ — the
系所課架查詢 sub-app. Endpoint contract (reverse-engineered from the
ExtJS page, 2026-06):

- ``CourseStructCtrl?action=getDept&type=chn&year=<y>`` →
  ``[['SU47','資工系 / Department of ...'], ...]`` (JS array literal)
- ``CourseStructCtrl?action=getUMD&type=chn&year=<y>&dept=<code>`` →
  school systems: U1 大學部 / M1 碩 / D1 博 / U2 雙主修 / U3 輔系
- ``CourseStructCtrl?action=getCssg&type=chn&year=<y>&dept=<code>&schSys=<sst>``
  → division list (often empty)
- ``CourseStructReportCtrl?action=getStruct&type=pdf&lang=&year=<y>``
  ``&deptCode=<code>&sst=<sst>&cssgno=<g>`` → the structure-table PDF

This deliberately does NOT subclass ``BaseScraper``: that ABC models
per-semester catalog scrapes (run(year, term)); the structure table is
per-(admission-year, department) and returns a single PDF.
"""
from __future__ import annotations

import ast
import io
import re
from typing import Any

import requests

BASE_URL = "https://courseap2.itc.ntnu.edu.tw/acadmOpenCourse"

# 一、校共同必修32.0學分 / 二、系必修課程，應修15.0學分 /
# 四、自由選修課程應修27.0學分 — the 應修 connector and the comma are
# both optional depending on the section.
_SECTION_RE = re.compile(
    r"^([一二三四五六七八九十])、(.+?)[，,]?(?:應修)?([\d.]+)學分",
)
# CSU0001 1 程式設計（一） 3.0 3.0 0.0   /
# MAU0180 1-1-2-1 E 微積分乙（一） 3.0 3.0 0.0
_COURSE_RE = re.compile(
    r"^([A-Z][A-Z0-9]{2,3}\d{4})\s+[\d\-]+\s+(?:E\s+)?(.+?)"
    r"\s+(\d+\.\d)\s+(\d+\.\d)\s+(\d+\.\d)\s*$",
)
# 1 數學必選修 / 2-1 資訊專題研究（一） — group headers inside a section
# (no trailing credit columns).
_GROUP_RE = re.compile(r"^[\d\-]+\s+(?:E\s+)?([^0-9].*?)$")

_CJK_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
            "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


class CourseStructureScraper:
    """Fetch department lists and structure-table PDFs from courseap2."""

    def __init__(self, session: requests.Session | None = None):
        self.session = session or requests.Session()
        self.session.headers.setdefault(
            "User-Agent", "Mozilla/5.0 (OOPAD-Final course-structure import)",
        )

    def _get_array(self, url: str) -> list[list[str]]:
        response = self.session.get(url, timeout=60)
        response.raise_for_status()
        text = response.text.strip()
        if not text.startswith("["):
            raise ValueError(
                f"unexpected non-array response from {url!r}: {text[:80]!r}"
            )
        # The endpoint returns a JS array literal with single quotes,
        # which is also a valid Python literal.
        return ast.literal_eval(text)

    def list_departments(self, year: int) -> list[tuple[str, str]]:
        rows = self._get_array(
            f"{BASE_URL}/CourseStructCtrl?action=getDept&type=chn&year={year}",
        )
        return [(code, name) for code, name in rows]

    def list_school_systems(
        self, year: int, dept_code: str,
    ) -> list[tuple[str, str]]:
        rows = self._get_array(
            f"{BASE_URL}/CourseStructCtrl?action=getUMD&type=chn"
            f"&year={year}&dept={dept_code}",
        )
        return [(code, name) for code, name in rows]

    def list_divisions(
        self, year: int, dept_code: str, sst: str = "U1",
    ) -> list[tuple[str, str]]:
        """組別 list for a department; empty for single-track departments.

        Multi-division departments publish ONE structure table per
        division — the division-less PDF interleaves every division's
        rows and must not be imported as-is.
        """
        rows = self._get_array(
            f"{BASE_URL}/CourseStructCtrl?action=getCssg&type=chn"
            f"&year={year}&dept={dept_code}&schSys={sst}",
        )
        return [(code, name) for code, name in rows]

    def fetch_structure_pdf(
        self, year: int, dept_code: str, sst: str = "U1", cssgno: str = "",
    ) -> bytes:
        response = self.session.get(
            f"{BASE_URL}/CourseStructReportCtrl?action=getStruct&type=pdf"
            f"&lang=&year={year}&deptCode={dept_code}&sst={sst}&cssgno={cssgno}",
            timeout=120,
        )
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "")
        if "pdf" not in content_type:
            raise ValueError(
                f"expected a PDF for {dept_code}/{sst}/{year}, "
                f"got {content_type!r}"
            )
        return response.content


def parse_structure_pdf(pdf_bytes: bytes) -> dict[str, Any]:
    """Parse a structure-table PDF into sections + course rows.

    Returns::

        {
          "title": "國立臺灣師範大學資訊工程學系課程架構表",
          "department_name": "資訊工程學系",
          "applicable_year": 115,
          "graduation_min_credits": 128.0,
          "sections": [
            {"index": 1, "name": "校共同必修", "min_credits": 32.0,
             "courses": []},
            {"index": 2, "name": "系必修課程", "min_credits": 15.0,
             "courses": [{"code", "name", "credits", "group"}, ...]},
            ...
          ],
        }

    Section 1 (common-required) and 4 (free electives) typically list
    no course codes — their rows are descriptive (中文/英文/通識/體育).
    """
    import pdfplumber  # local import keeps Django startup light

    lines: list[str] = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            lines.extend((page.extract_text() or "").splitlines())

    title = ""
    department_name = ""
    division_name = ""
    applicable_year: int | None = None
    graduation_min: float | None = None
    sections: list[dict[str, Any]] = []
    current_section: dict[str, Any] | None = None
    current_group: str | None = None
    expect_totals = False
    previous_line = ""

    for raw in lines:
        line = raw.strip()
        if not line:
            continue

        if not title and line.endswith("課程架構表"):
            title = line
            match = re.match(r"國立臺灣師範大學(.+)課程架構表", line)
            department_name = match.group(1) if match else line
            previous_line = line
            continue

        if line.startswith("適用入學年度"):
            expect_totals = True
            # Division-scoped reports print the 組別 name on its own
            # line between the title and this header.
            if previous_line and previous_line != title:
                division_name = previous_line
            previous_line = line
            continue
        previous_line = line
        if expect_totals:
            expect_totals = False
            # Departments with 組別 insert the division name into the
            # totals row ("115 學校健康教育學群 32.0 ..."), so keep only
            # the numeric tokens: first = 適用入學年度, last = 畢業最低
            # 總學分.
            tokens = [
                token
                for token in line.replace("學分", "").split()
                if re.fullmatch(r"[\d.]+", token)
            ]
            if len(tokens) >= 2:
                applicable_year = int(float(tokens[0]))
                graduation_min = float(tokens[-1])
            continue

        section_match = _SECTION_RE.match(line)
        if section_match:
            current_section = {
                "index": _CJK_NUM.get(section_match.group(1), 0),
                "name": section_match.group(2).strip("，, "),
                "min_credits": float(section_match.group(3)),
                "courses": [],
            }
            sections.append(current_section)
            current_group = None
            continue

        if current_section is None:
            continue

        course_match = _COURSE_RE.match(line)
        if course_match:
            current_section["courses"].append({
                "code": course_match.group(1),
                "name": course_match.group(2).strip(),
                "credits": float(course_match.group(3)),
                "group": current_group,
            })
            continue

        group_match = _GROUP_RE.match(line)
        if group_match and not line.startswith("應修"):
            current_group = group_match.group(1).strip()

    return {
        "title": title,
        "department_name": department_name,
        "division_name": division_name,
        "applicable_year": applicable_year,
        "graduation_min_credits": graduation_min,
        "sections": sections,
    }
