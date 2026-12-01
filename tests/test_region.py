"""伺服器切換：代碼驗證、快取檔名帶伺服器、舊版台服快取改名沿用、查詢網址帶伺服器。"""
import json

import pytest

from solare import advisor as A
from solare import history as H


@pytest.fixture(autouse=True)
def restore_region(monkeypatch, tmp_path):
    monkeypatch.setattr(A, "CACHE_DIR", str(tmp_path))
    yield
    A.set_region("TW")


def test_set_region_case_insensitive():
    assert A.set_region("na") == "NA" and A.REGION == "NA"


def test_set_region_rejects_unknown():
    with pytest.raises(A.AdvisorError):
        A.set_region("XX")


def test_set_region_default_tw():
    assert A.set_region(None) == "TW"


def test_cache_path_includes_region(tmp_path):
    A.set_region("EU")
    assert A.cache_path("history", "me") == str(tmp_path / "history_EU_me.json")


def test_legacy_tw_cache_renamed(tmp_path):
    (tmp_path / "history_me.json").write_text("{}", encoding="utf-8")
    A.set_region("TW")
    p = A.cache_path("history", "me")
    assert p == str(tmp_path / "history_TW_me.json")
    assert (tmp_path / "history_TW_me.json").exists() and not (tmp_path / "history_me.json").exists()


def test_legacy_cache_not_used_for_other_region(tmp_path):
    (tmp_path / "history_me.json").write_text("{}", encoding="utf-8")
    A.set_region("NA")
    A.cache_path("history", "me")
    assert (tmp_path / "history_me.json").exists()          # 舊台服資料不能被拿去當 NA 的


def test_legacy_profile_renamed(tmp_path):
    (tmp_path / "profile_甲乙.json").write_text(json.dumps({"nick": "甲乙"}), encoding="utf-8")
    assert A.load_profile("甲乙")["nick"] == "甲乙"
    assert (tmp_path / "profile_TW_甲乙.json").exists()


def test_query_uses_region(monkeypatch):
    paths = []

    def fake_get(path, params):
        paths.append(path)
        return {"season": 9, "rank_rating": 1600, "pagination": {"has_more": False}, "matches": []}
    monkeypatch.setattr(A, "api_get", fake_get)
    A.set_region("KR")
    H.update("me", 50)
    A.fetch_player("me")
    assert paths == ["/players/KR/me", "/players/KR/me"]
