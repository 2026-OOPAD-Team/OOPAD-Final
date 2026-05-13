import re
import time
from pathlib import Path
from typing import Any

import pandas as pd
import requests
from playwright.sync_api import Request, sync_playwright

from tools.scrapers.base import BaseScraper, ScraperResult
from tools.scrapers.cache_manager import CacheManager

EXPORT_ENDPOINT = "https://courseap2.itc.ntnu.edu.tw/acadmOpenCourse/CofopdlByAcadmRpt"


class NTNUScraper(BaseScraper):
    """師大課程爬蟲。

    策略：使用 Playwright 填寫表單並觸發 POST 請求，
    攔截該請求的表單資料 (POST Body) 與 Session Cookie，
    再以 requests 重新發送相同的 POST 請求直接取得 XLS 檔案。
    """

    URL = "https://courseap2.itc.ntnu.edu.tw/acadmOpenCourse/index.jsp"

    def __init__(self):
        super().__init__(school_id="ntnu")
        self.cache_manager = CacheManager()

    def navigate_to_query_page(self, page) -> None:
        page.goto(self.URL)
        page.wait_for_load_state("networkidle")
        page.locator(".x-tree-node-text", has_text="開課和課程大綱查詢").click()
        time.sleep(3)

    def run(self, year: str, term: str) -> ScraperResult:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=False)
            context = browser.new_context(accept_downloads=True)
            page = context.new_page()

            captured_post_data: list[str | None] = []

            def on_request(request: Request):
                if EXPORT_ENDPOINT in request.url:
                    post_data = request.post_data
                    print(f"  [攔截 POST] Body: {post_data}")
                    captured_post_data.append(post_data)

            context.on("request", on_request)

            try:
                self.navigate_to_query_page(page)
                frame = page.frame_locator("#C1_iframe").nth(1)

                print(f"正在填寫：{year} 學年度 第 {term} 學期")
                frame.locator('#year1-inputEl').fill(year)

                print(f"正在選擇學期({term})...")
                cofopd_frame = next(
                    (f for f in page.frames if "CofopdlCtrl" in f.url), None
                )
                if cofopd_frame is None:
                    raise RuntimeError("找不到開課查詢的 iframe。")
                cofopd_frame.evaluate(f"Ext.getCmp('term1').setValue('{term}')")
                time.sleep(0.5)

                print("點擊匯出按鈕，等待 POST 請求...")
                frame.locator('#btn_1-btnEl').click()

                start = time.time()
                while not captured_post_data and (time.time() - start) < 30:
                    time.sleep(0.5)

                if not captured_post_data:
                    return ScraperResult(success=False, error_message="未攔截到 POST Body。")

                post_body = captured_post_data[0]
                print("已取得 POST Body，準備直接下載...")

                cookies = {c["name"]: c["value"] for c in context.cookies()}
                browser.close()

                response = requests.post(
                    EXPORT_ENDPOINT,
                    data=post_body,
                    cookies=cookies,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    timeout=300,
                    stream=True
                )
                response.raise_for_status()

                download_path = Path("cache/raw") / f"ntnu_{year}_{term}.xls"
                download_path.write_bytes(response.content)
                size_mb = len(response.content) / 1024 / 1024
                print(f"下載完成！大小：{size_mb:.2f} MB，已儲存至：{download_path}")

                data = self._parse_xls(download_path, f"{year}-{term}")
                self.cache_manager.save_staged(self.school_id, year, term, data)
                return ScraperResult(success=True, data=data)

            except Exception as e:
                print(f"錯誤：{str(e)}")
                return ScraperResult(success=False, error_message=str(e))
            finally:
                if not browser.is_connected():
                    pass
                else:
                    browser.close()

    def _parse_xls(self, file_path: Path, semester: str) -> list[dict[str, Any]]:
        try:
            dfs = pd.read_html(str(file_path))
            raw = dfs[0].to_dict(orient="records") if dfs else []
        except Exception:
            raw = pd.read_excel(file_path).to_dict(orient="records")
        return self._map_to_standard_format(raw, semester)

    def _parse_time_slots(self, time_str: str) -> list[dict]:
        """解析單一時間字串，例如 '二 9-10' 或 '五 1,2'"""
        day_map = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7}
        all_periods = ["0"] + [str(i) for i in range(1, 11)] + ["A", "B", "C", "D"]

        match = re.match(r"([一二三四五六日])\s+([\w,-]+)", time_str)
        if not match:
            return []

        day_str, p_str = match.groups()
        day = day_map.get(day_str)
        if not day:
            return []

        timeslots = []
        # 處理範圍 (9-10) 或 清單 (1,2)
        if "-" in p_str:
            parts = [s.strip() for s in p_str.split("-")]
            if len(parts) == 2:
                try:
                    s_idx = all_periods.index(parts[0])
                    e_idx = all_periods.index(parts[1])
                    for i in range(s_idx, e_idx + 1):
                        timeslots.append({"day": day, "period": all_periods[i]})
                except ValueError:
                    timeslots.append({"day": day, "period": p_str})
        else:
            for p in p_str.replace(",", " ").split():
                timeslots.append({"day": day, "period": p.strip()})

        return timeslots

    def _detect_campus(self, location_str: str) -> str:
        """根據教室地點識別校區"""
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

        timeslots = []
        classrooms = set()
        parts = [p.strip() for p in raw_str.split(",")]

        for part in parts:
            # 師大格式: "二 9-10 社科研607"
            match = re.match(r"([一二三四五六日]\s+[\w,-]+)\s+(.*)", part)
            if match:
                time_part, loc = match.groups()
                timeslots.extend(self._parse_time_slots(time_part))
                if loc:
                    classrooms.add(loc.strip())
            else:
                # 處理只有時間沒有地點的情況
                timeslots.extend(self._parse_time_slots(part))

        return timeslots, ", ".join(sorted(classrooms))


    def _map_to_standard_format(self, raw_records: list, semester: str) -> list[dict]:
        """將師大匯出格式的欄位對應至 CourseOffering 欄位。"""
        category_map = {"必": "required", "選": "elective", "通": "ge"}
        result = []
        for r in raw_records:
            serial_num = r.get("開課序號")
            course_code = r.get("開課代碼")
            if not serial_num or str(serial_num) == "nan":
                continue

            time_loc_str = str(r.get("地點時間", ""))
            timeslots, classroom = self._parse_location_time(time_loc_str)

            campus = self._detect_campus(classroom)
            result.append({
                "serial_number": str(serial_num).strip(),
                "course_code": str(course_code).strip(),
                "name": str(r.get("中文課程名稱", "")).strip(),
                "english_name": str(r.get("英文課程名稱", "")).strip(),
                "department": str(r.get("系所", "")).strip(),
                "credits": int(r.get("學分", 0) or 0),
                "teacher_name": str(r.get("教師", "")).strip(),
                "category": category_map.get(str(r.get("必/選", "")).strip(), "elective"),
                "capacity": int(r.get("限修人數", 0) or 0),
                "add_rule": str(r.get("限修條件", "") or "").strip(),
                "description": str(r.get("備註", "") or "").strip(),
                "classroom": classroom,
                "campus": campus,
                "timeslots": timeslots,
            })

        return result

