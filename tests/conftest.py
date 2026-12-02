"""所有測試共用：快取一律寫到暫存資料夾，不碰使用者真正的 cache/（遇過的人名、樣本等）。"""
import pytest

from solare import advisor as A
from solare import names


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(names, "_data", None)
    monkeypatch.setattr(names, "_index", {})
