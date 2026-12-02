"""相性：對戰分析表補上沒遇過的職業（大數據）、懸浮面板顯示這場隊友的相性。"""
import pytest

from solare import advisor as A
from solare import analysis as AN
from solare import session as S

from tests.test_analysis import ME, match


@pytest.fixture
def matrix(monkeypatch):
    monkeypatch.setattr(A, "_MATRIX", {A.REGION: {"mates": {"30:1": {"8:1": [0.10, 90], "11:1": [-0.20, 40]}},
                                                  "enemies": {"30:1": {"23:1": [0.05, 60]}}}})
    monkeypatch.setitem(A.RULES, "shrink_k", 10)


def test_unseen_classes_filled_from_big_data(matrix):
    ms = [match(1, "2026-11-01 20:00", True, 20, (30, 1), [(8, 1), (0, 1)], [(5, 1)])]
    mates = {(r["cls"], r["branch"]): r for r in AN.class_table(ms, ME, "allies")}
    lahn = mates[(11, 1)]                                   # 沒同場過的蘭(覺)：只有大數據
    assert lahn["n"] == 0 and lahn["wr"] is None and lahn["diff"] is None
    assert lahn["big"] == pytest.approx(-0.20) and lahn["adj"] == pytest.approx(-0.20 * 40 / 50)
    assert mates[(8, 1)]["n"] == 1                          # 同場過的照常
    enemies = {(r["cls"], r["branch"]) for r in AN.class_table(ms, ME, "enemies")}
    assert (23, 1) in enemies and (5, 1) in enemies


def test_compat_value_profile_then_big_data(matrix):
    profile = {"my_class": [30, 1], "class_adj": {"8:1": [0.07, 12, 90]}}
    assert S.compat_value(profile, 8, 1) == pytest.approx(0.07)               # 個人檔案優先
    assert S.compat_value(profile, 11, 1) == pytest.approx(-0.20 * 40 / 50)   # 沒有個人資料 → 大數據
    assert S.compat_value(profile, 24, 2) is None                             # 都沒有
    assert S.compat_value(profile, None, None) is None
