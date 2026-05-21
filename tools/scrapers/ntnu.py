"""NTNU course-catalog scraper.

Strategy: drive the NTNU course-query site with Playwright to populate
the export form, intercept the resulting POST request, then replay it
with `requests` to download the XLS directly. The XLS is then parsed
into standardized records.

Headless mode is controlled by the `SCRAPER_HEADED` environment
variable so the default works in CI / Docker / Linux servers:

- `SCRAPER_HEADED=1` -> browser window visible (for local debugging)
- otherwise         -> headless (default)

We rely on Playwright's bundled chromium, so there is no dependency on
Microsoft Edge being installed locally.
"""
from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path
from typing import Any

from tools.scrapers.base import BaseScraper, ScraperResult
from tools.scrapers.cache_manager import CacheManager

logger = logging.getLogger(__name__)

EXPORT_ENDPOINT = "https://courseap2.itc.ntnu.edu.tw/acadmOpenCourse/CofopdlByAcadmRpt"

# NTNU period sequence: 0, 1..10, A, B, C, D
_ALL_PERIODS: list[str] = ["0", *(str(i) for i in range(1, 11)), "A", "B", "C", "D"]
_DAY_MAP: dict[str, int] = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7,
}
_CATEGORY_MAP: dict[str, str] = {"必": "required", "選": "elective", "通": "ge"}


def _is_headless() -> bool:
    """Default to headless; opt in to a visible browser via env."""
    return os.environ.get("SCRAPER_HEADED", "").strip() not in ("1", "true", "True")


class NTNUScraper(BaseScraper):
    """師大課程爬蟲。"""

    URL = "https://courseap2.itc.ntnu.edu.tw/acadmOpenCourse/index.jsp"

    def __init__(self) -> None:
        super().__init__(school_id="ntnu")
        self.cache_manager = CacheManager(school_id=self.school_id)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def run(self, year: str, term: str) -> ScraperResult:
        # Import playwright lazily so importing this module does not
        # fail in environments where playwright is not installed.
        try:
            from playwright.sync_api import Request, sync_playwright
        except ImportError:  # pragma: no cover - exercised via integration
            return ScraperResult(
                success=False,
                error_message=(
                    "playwright is not installed. Run "
                    "`uv sync` then `uv run playwright install chromium`."
                ),
            )

        captured_post_data: list[str | None] = []

        def on_request(request: Request) -> None:
            if EXPORT_ENDPOINT in request.url:
                logger.info("Captured export POST for %s-%s", year, term)
                captured_post_data.append(request.post_data)

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=_is_headless())
            try:
                context = browser.new_context(accept_downloads=True)
                page = context.new_page()
                context.on("request", on_request)

                try:
                    self._navigate_to_query_page(page)
                    frame = page.frame_locator("#C1_iframe").nth(1)

                    logger.info("Filling form: year=%s term=%s", year, term)
                    frame.locator("#year1-inputEl").fill(year)

                    cofopd_frame = next(
                        (f for f in page.frames if "CofopdlCtrl" in f.url), None
                    )
                    if cofopd_frame is None:
                        return ScraperResult(
                            success=False,
                            error_message="找不到開課查詢的 iframe (CofopdlCtrl)。",
                        )
                    cofopd_frame.evaluate(f"Ext.getCmp('term1').setValue('{term}')")

                    logger.info("Triggering export and waiting for POST...")
                    # The export POST originates from the iframe, not the
                    # top-level page. page.expect_request listens only at
                    # the page scope and misses iframe-initiated requests
                    # — context.on('request', ...) registered above is
                    # what catches them. Click the button, then poll the
                    # shared capture list for up to 30s.
                    frame.locator("#btn_1-btnEl").click()
                    deadline = time.time() + 30
                    while not captured_post_data and time.time() < deadline:
                        page.wait_for_timeout(250)
                    if not captured_post_data:
                        return ScraperResult(
                            success=False,
                            error_message=(
                                "30 秒內未攔截到匯出 POST。NTNU 系統可能變動，"
                                "請檢查 #btn_1-btnEl 點擊是否仍會觸發匯出。"
                            ),
                        )

                    post_body = captured_post_data[0]
                    cookies = {c["name"]: c["value"] for c in context.cookies()}
                except Exception as e:
                    logger.exception("Scraper navigation/capture failed")
                    return ScraperResult(success=False, error_message=str(e))
            finally:
                browser.close()

        # Browser closed — replay the POST with plain HTTP.
        try:
            import requests
        except ImportError:  # pragma: no cover
            return ScraperResult(
                success=False,
                error_message="requests is not installed. Run `uv sync`.",
            )

        try:
            response = requests.post(
                EXPORT_ENDPOINT,
                data=post_body,
                cookies=cookies,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=300,
                stream=True,
            )
            response.raise_for_status()
        except requests.RequestException as e:
            logger.exception("XLS download failed")
            return ScraperResult(success=False, error_message=f"下載失敗: {e}")

        download_path = self.cache_manager.raw_file(year, term, ext="xls")
        download_path.write_bytes(response.content)
        size_mb = len(response.content) / 1024 / 1024
        logger.info("Downloaded %.2f MB to %s", size_mb, download_path)

        try:
            data = self.parse_raw(download_path, f"{year}-{term}")
        except Exception as e:
            logger.exception("XLS parsing failed")
            return ScraperResult(success=False, error_message=f"解析失敗: {e}")

        self.cache_manager.save_staged(year, term, data)
        return ScraperResult(success=True, data=data)

    def parse_raw(self, file_path: Path, semester: str) -> list[dict[str, Any]]:
        """Public entry point: parse a downloaded XLS into standard records.

        Tries `pandas.read_html` first (NTNU's XLS is actually an HTML
        table) and falls back to `pandas.read_excel`. Both readers raise
        explicit exceptions if neither path works, so we don't silently
        emit empty data.
        """
        import pandas as pd

        records: list[dict] | None = None
        last_error: Exception | None = None
        for reader_name, reader in (
            ("read_html", lambda: pd.read_html(str(file_path))),
            ("read_excel", lambda: [pd.read_excel(file_path)]),
        ):
            try:
                dfs = reader()
                if dfs:
                    records = dfs[0].to_dict(orient="records")
                    logger.debug("Parsed %s with pandas.%s", file_path, reader_name)
                    break
            except (ValueError, ImportError, FileNotFoundError) as exc:
                last_error = exc
                logger.debug(
                    "pandas.%s failed for %s: %s", reader_name, file_path, exc
                )
                continue

        if records is None:
            raise RuntimeError(
                f"Could not parse {file_path} with read_html or read_excel: "
                f"{last_error}"
            )

        return self._map_to_standard_format(records, semester)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _navigate_to_query_page(self, page) -> None:
        # NTNU's course-query server is occasionally slow (and Chromium
        # cold start adds another few seconds), so the default 30s
        # Playwright timeout was triggering false negatives on early
        # iterations of a batch scrape — the same year+term combo
        # would succeed once the browser warmed up. Bump the navigation
        # budget to 120s and retry twice on any nav error with
        # exponential backoff so transient slowness no longer kills a
        # whole semester. Diagnosed when an initial sweep of 111/112
        # came back empty from 30s timeouts, but the same calls
        # succeeded on retry with no other change.
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                page.goto(self.URL, timeout=120_000, wait_until="load")
                page.wait_for_load_state("networkidle", timeout=120_000)
                break
            except Exception as exc:  # noqa: BLE001 — retry on any nav error
                last_error = exc
                if attempt == 2:
                    raise
                time.sleep(5 * (attempt + 1))
        page.locator(".x-tree-node-text", has_text="開課和課程大綱查詢").click()
        # No idempotent signal to wait on for the iframe lazy-load, so a
        # short fixed delay is unfortunately the most reliable hook.
        time.sleep(3)

    @staticmethod
    def _parse_time_slots(time_str: str) -> list[dict]:
        """Parse '二 9-10' or '五 1,2' into [{'day', 'period'}, ...].

        Returns an empty list if the string is unparseable or the range
        endpoints are unknown — we never emit a record with a raw,
        unverified period_code that the time-converter would silently
        drop downstream.
        """
        # Outer regex accepts any A-Z letter (or digits / comma / dash) so
        # we can iterate the codes inside and selectively skip the ones
        # that aren't in NTNU's period vocabulary instead of throwing the
        # whole entry away.
        match = re.match(r"([一二三四五六日])\s+([0-9A-Za-z,\-]+)", time_str)
        if not match:
            return []

        day_str, p_str = match.groups()
        day = _DAY_MAP.get(day_str)
        if not day:
            return []

        slots: list[dict] = []
        if "-" in p_str:
            parts = [s.strip() for s in p_str.split("-")]
            if len(parts) != 2:
                logger.warning("Unexpected range syntax: %r", p_str)
                return []
            try:
                s_idx = _ALL_PERIODS.index(parts[0])
                e_idx = _ALL_PERIODS.index(parts[1])
            except ValueError:
                logger.warning(
                    "Range endpoints not in known period set: %r", p_str
                )
                return []
            if s_idx > e_idx:
                logger.warning("Range reversed: %r", p_str)
                return []
            for i in range(s_idx, e_idx + 1):
                slots.append({"day": day, "period": _ALL_PERIODS[i]})
            return slots

        for p in p_str.replace(",", " ").split():
            code = p.strip()
            if code not in _ALL_PERIODS:
                logger.warning("Unknown period code: %r", code)
                continue
            slots.append({"day": day, "period": code})
        return slots

    @staticmethod
    def _detect_campus(location_str: str) -> str:
        """Best-effort campus detection from a classroom string."""
        if "本部" in location_str or "和平" in location_str:
            return "校本部"
        if "公館" in location_str:
            return "公館校區"
        if "林口" in location_str:
            return "林口校區"
        return ""

    def _parse_location_time(self, raw_str: str) -> tuple[list[dict], str]:
        if not raw_str or str(raw_str) == "nan":
            return [], ""

        timeslots: list[dict] = []
        classrooms: set[str] = set()
        parts = [p.strip() for p in raw_str.split(",")]

        for part in parts:
            # NTNU format: "二 9-10 社科研607"
            match = re.match(r"([一二三四五六日]\s+[0-9A-Za-z,\-]+)\s+(.*)", part)
            if match:
                time_part, loc = match.groups()
                timeslots.extend(self._parse_time_slots(time_part))
                if loc:
                    classrooms.add(loc.strip())
            else:
                timeslots.extend(self._parse_time_slots(part))

        return timeslots, ", ".join(sorted(classrooms))

    @staticmethod
    def _to_int(value: Any, default: int = 0) -> int:
        """Coerce a possibly-floaty / possibly-stringy value to int.

        Handles cases like "3.0", 3.0, "3", "", None — pandas read_html
        and read_excel produce all of these for the same column
        depending on file format and locale.
        """
        if value is None or value == "":
            return default
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default

    def _map_to_standard_format(
        self, raw_records: list, semester: str
    ) -> list[dict]:
        """Map raw NTNU export rows into the CourseOffering record shape."""
        result: list[dict] = []
        unknown_campus_seen = 0

        for r in raw_records:
            serial_num = r.get("開課序號")
            if not serial_num or str(serial_num) == "nan":
                continue

            time_loc_str = str(r.get("地點時間", ""))
            timeslots, classroom = self._parse_location_time(time_loc_str)
            campus = self._detect_campus(classroom)
            if classroom and not campus:
                unknown_campus_seen += 1

            result.append({
                "serial_number": str(serial_num).strip(),
                "course_code": str(r.get("開課代碼", "")).strip(),
                "name": str(r.get("中文課程名稱", "")).strip(),
                "english_name": str(r.get("英文課程名稱", "")).strip(),
                "department": str(r.get("系所", "")).strip(),
                "credits": self._to_int(r.get("學分", 0)),
                "teacher_name": str(r.get("教師", "")).strip(),
                "category": _CATEGORY_MAP.get(
                    str(r.get("必/選", "")).strip(), "elective"
                ),
                "capacity": self._to_int(r.get("限修人數", 0)),
                "add_rule": str(r.get("限修條件", "") or "").strip(),
                "description": str(r.get("備註", "") or "").strip(),
                "classroom": classroom,
                "campus": campus,
                "timeslots": timeslots,
            })

        if unknown_campus_seen:
            logger.warning(
                "%d records had a classroom but no recognizable campus hint "
                "(falling back to default schedule)",
                unknown_campus_seen,
            )

        logger.info("Parsed %d records for semester %s", len(result), semester)
        return result
