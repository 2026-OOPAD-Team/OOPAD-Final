import json
import os
from pathlib import Path


class CacheManager:
    """管理 /cache 的階層式快取資料"""

    def __init__(self, base_dir: str = "cache"):
        self.base_path = Path(base_dir)
        # 更新後的路徑結構
        self.xls_path = self.base_path / "scraped" / "ntnu" / "xls"
        self.pdf_path = self.base_path / "curriculum" / "ntnu" / "pdf"
        self.json_path = self.base_path / "processed" / "json"
        self._ensure_dirs()

    def _ensure_dirs(self):
        self.xls_path.mkdir(parents=True, exist_ok=True)
        self.pdf_path.mkdir(parents=True, exist_ok=True)
        self.json_path.mkdir(parents=True, exist_ok=True)

    def save_staged(self, school_id: str, year: str, term: str, data: list) -> str:
        """儲存標準化後的 JSON 資料"""
        filename = f"{school_id}_{year}_{term}.json"
        file_path = self.json_path / filename

        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        return str(file_path)

    def get_latest_staged(self, school_id: str) -> Path | None:
        """獲取指定學校的最新處理後檔案"""
        files = list(self.json_path.glob(f"{school_id}_*.json"))
        if not files:
            return None
        return sorted(files)[-1]

    def cleanup(self, keep_count: int = 1):
        """清理舊快取，預設僅保留最新的一份"""
        for folder in [self.xls_path, self.json_path]:
            files = sorted(folder.glob("*.*"))
            if len(files) > keep_count:
                for f in files[:-keep_count]:
                    os.remove(f)
