"""職業圖示：指紋比對、學習、圖示職業＋分支比例。用畫出來的假圖示，不需要遊戲截圖。"""
from datetime import datetime

import cv2
import numpy as np
import pytest

from solare import advisor as A
from solare import icons
from solare import session as S


def fake_icon(kind, shift=0, color=(255, 255, 255)):
    """畫一個 64x64 的假圖示：0＝十字、1＝圓、2＝三角形。color 模擬敵我顏色不同。"""
    img = np.zeros((64, 64, 3), np.uint8)
    c = 32 + shift
    if kind == 0:
        cv2.line(img, (c - 12, 32), (c + 12, 32), color, 3)
        cv2.line(img, (c, 20), (c, 44), color, 3)
    elif kind == 1:
        cv2.circle(img, (c, 32), 11, color, 3)
    else:
        cv2.polylines(img, [np.array([(c, 20), (c - 12, 43), (c + 12, 43)])], True, color, 3)
    return img


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(icons, "DB_PATH", str(tmp_path / "fp.json"))
    monkeypatch.setattr(icons, "_db", None)
    icons.learn("side", [(c, fake_icon(c)) for c in (0, 1, 2) for _ in range(3)])
    return tmp_path


def test_classify_tolerates_shift_and_team_color(db):
    assert icons.classify(fake_icon(1, shift=2, color=(60, 60, 230)), "side") == 1   # 位置偏移＋敵方紅色
    assert icons.classify(fake_icon(2, shift=-4, color=(230, 120, 40)), "side") == 2


def test_unknown_when_no_templates(db):
    assert icons.classify(fake_icon(0), "voice") is None


def test_learn_rejects_mislabeled(db):
    # 明顯是十字卻標成圓：不收
    assert icons.learn("side", [(1, fake_icon(0))]) == 0


def test_learn_does_not_touch_shipped_file(db):
    # 學習只寫 cache/icons/，附在專案的指紋檔不變（不然每場打完都有檔案要上傳、別人更新會衝突）
    assert not (db / "fp.json").exists()
    assert (db / "icons" / "samples_side.json").exists()


def test_export_base_only_stores_numbers(db):
    import json
    icons.export_base("side", icons._load_samples("side"))
    raw = json.loads((db / "fp.json").read_text(encoding="utf-8"))
    assert set(raw["side"]) == {"0", "1", "2"} and len(raw["side"]["0"]) == icons.FP_N ** 2


def test_new_class_is_learned_even_if_similar(db):
    # 還沒有樣板的職業：標記來自 API 紀錄，即使長得像別的職業也要收
    assert icons.learn("side", [(7, fake_icon(1, shift=1))]) == 1


def test_vote_majority(db):
    assert icons.vote([fake_icon(2), fake_icon(2), fake_icon(0)], "side") == 2


def card(recent):
    return {"nick": "A", "class": 30, "branch": 1, "share": 1.0, "recent": recent}


def test_icon_class_branch_by_ratio():
    # 圖示說是守護者(5)：近期玩守護者 3 場繼承、1 場覺醒 → 繼承
    recent = [(5, 2, True), (5, 2, False), (5, 2, True), (5, 1, False), (30, 1, True)]
    c = S.with_icon_class(card(recent), 5)
    assert (c["class"], c["branch"], c["class_n"]) == (5, 2, 3)
    assert c["share"] == 3 / 5 and c["class_wr"] == 2 / 3


def test_icon_class_single_form_and_unseen():
    assert S.with_icon_class(card([(30, 1, True)]), 34)["branch"] == A.SINGLE_FORM[34]
    c = S.with_icon_class(card([(30, 1, True)]), 5)        # 近期沒玩過守護者 → 分支未知
    assert c["class"] == 5 and c["branch"] is None


def test_icon_class_keeps_manual_and_none():
    m = dict(card([]), class_manual=True)
    assert S.with_icon_class(m, 5) is m
    assert S.with_icon_class(card([]), None)["class"] == 30


def test_unknown_branch_skips_zero_grab_rule():
    # 守護者分支未知（覺醒 2 抓、繼承 1 抓，其實都有抓）：不能判成 0 抓
    prof = {"my_class": [30, 1], "zero_grab_adj": -0.20, "class_adj": {}}
    mates = [{"nick": "A", "class": 5, "branch": None, "recent_wr": None, "recent_n": 0},
             {"nick": "B", "class": 31, "branch": 1, "recent_wr": None, "recent_n": 0}]
    v, log = A.decide(prof, 1600, mates, [1600, 1600])
    assert not any("0 抓（提醒" in s for s in log)


def test_label_from_matches_uses_time_and_name():
    ms = [{"match_date": "2026-11-30T12:00:00Z", "allies": [{"user_nickname": "甲乙丙", "class_type": 9}],
           "enemies": [{"user_nickname": "Kappa", "class_type": 26}]}]
    local = datetime.fromisoformat("2026-11-30T12:00:00+00:00").astimezone().replace(tzinfo=None)
    assert S.label_from_matches("甲乙丁", local, ms) == 9          # OCR 錯一字也對得上
    assert S.label_from_matches("kappa", local, ms) == 26
    from datetime import timedelta
    assert S.label_from_matches("Kappa", local + timedelta(hours=1), ms) is None   # 時間差太多
