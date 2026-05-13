import os
import shutil

from tools.scrapers.cache_manager import CacheManager


class TestCacheManager:
    @classmethod
    def setup_class(cls):
        # 使用測試用的臨時目錄
        cls.test_cache_dir = "test_cache"
        cls.manager = CacheManager(base_dir=cls.test_cache_dir)

    @classmethod
    def teardown_class(cls):
        # 清理測試目錄
        if os.path.exists(cls.test_cache_dir):
            shutil.rmtree(cls.test_cache_dir)

    def test_directory_creation(self):
        """測試是否正確建立了階層式目錄。"""
        assert os.path.exists(os.path.join(self.test_cache_dir, "scraped/ntnu/xls"))
        assert os.path.exists(os.path.join(self.test_cache_dir, "curriculum/ntnu/pdf"))
        assert os.path.exists(os.path.join(self.test_cache_dir, "processed/json"))

    def test_save_and_get_staged(self):
        """測試儲存與讀取 JSON 快取的功能。"""
        test_data = [{"code": "TEST", "name": "Test Course"}]
        path = self.manager.save_staged("ntnu", "112", "1", test_data)

        assert os.path.exists(path)
        assert "ntnu_112_1.json" in path

        latest = self.manager.get_latest_staged("ntnu")
        assert latest is not None
        assert "ntnu_112_1.json" in str(latest)
