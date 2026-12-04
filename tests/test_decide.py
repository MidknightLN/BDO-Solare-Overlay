"""decide() 規則測試：純邏輯，不需要 API key。"""
from solare.advisor import decide, raw_profile

# 羽士(覺) 本身沒抓；相性取自規格第 5 節的方向
PROFILE = {
    "my_class": [30, 1],
    "zero_grab_adj": -0.20,
    "class_adj": {
        "11:1": [0.12, 20, 30],   # 蘭(覺) 優勢
        "24:2": [0.10, 15, 20],   # 女武神(繼) 優勢
        "31:1": [-0.09, 15, 20],  # 女巫(覺) 劣勢
        "21:2": [-0.10, 10, 20],  # 梅花(繼) 劣勢
        "12:1": [-0.20, 1, 2],    # 樣本不足 → 不計
    },
}


def mate(nick, c, b, wr=0.5, n=20):
    return {"nick": nick, "class": c, "branch": b, "recent_wr": wr, "recent_n": n}


def test_zero_grab_hard_rule():
    # 規格第 7 節範例：羽士 + 女巫(覺) + 梅花(繼) → 0 抓 → 退
    v, log = decide(PROFILE, 1550, [mate("A", 31, 1), mate("B", 21, 2)], [1520, 1480])
    assert v == "退出" and "0 抓" in log[0]


def test_rating_gap_rule():
    v, log = decide(PROFILE, 1600, [mate("A", 0, 1), mate("B", 11, 1)], [1390, 1600])
    assert v == "退出" and "A" in log[0]


def test_rating_gap_applies_at_high_rating():
    # 不設分數下限：高分段差 150 也要退
    v, log = decide(PROFILE, 1800, [mate("A", 0, 1), mate("B", 11, 1)], [1650, 1800])
    assert v == "退出" and "A" in log[0]


def test_rating_gap_below_threshold():
    v, _ = decide(PROFILE, 1800, [mate("A", 0, 1), mate("B", 11, 1)], [1651, 1800])
    assert v == "打"


def test_unknown_class_skips_zero_grab():
    # 一位職業未知 + 一位沒抓：規格說不套用 0 抓規則，也不能偷偷扣分
    v, log = decide(PROFILE, 1550, [mate("A", None, None), mate("B", 31, 1)], [1500, 1500])
    assert v == "打"
    assert any("0 抓規則未檢查" in s for s in log)


def test_class_adj_is_reference_only():
    # 相性只當參考：女巫(覺) 相性 -9% 不扣分，列出時標「參考」
    v, log = decide(PROFILE, 1550, [mate("A", 31, 1, wr=0.30), mate("B", 0, 1)], [1500, 1500])
    assert v == "打"
    assert any("相性" in s and "（參考）" in s for s in log)


def test_recent_wr_off_by_default():
    v, log = decide(PROFILE, 1550, [mate("A", 0, 1, wr=0.30), mate("B", 0, 1, wr=0.35)], [1500, 1500])
    assert v == "打" and not any("近期勝率" in s for s in log)


def test_recent_wr_both_low_reminds(monkeypatch):
    from solare import advisor
    monkeypatch.setitem(advisor.HINTS, "recent_wr", True)
    v, log = decide(PROFILE, 1550, [mate("A", 0, 1, wr=0.30), mate("B", 0, 1, wr=0.35)], [1500, 1500])
    assert v == "退出" and any("近期勝率偏低" in s for s in log)


def test_class_score_switch(monkeypatch):
    # 開關打開時恢復計分：女巫相性 -1 + 近期勝率低 -1 = -2
    from solare import advisor
    monkeypatch.setitem(advisor.RULES, "class_score", True)
    monkeypatch.setitem(advisor.HINTS, "recent_wr", True)
    v, log = decide(PROFILE, 1550, [mate("A", 31, 1, wr=0.30), mate("B", 0, 1)], [1500, 1500])
    assert v == "退出" and any("相性不佳" in s for s in log)


def test_score_play_with_good_mates():
    v, _ = decide(PROFILE, 1550, [mate("A", 11, 1), mate("B", 24, 2)], [1500, 1500])
    assert v == "打"


def test_small_sample_ignored():
    v, log = decide(PROFILE, 1550, [mate("A", 12, 1), mate("B", 0, 1)], [1500, 1500])
    assert v == "打" and not any("狂戰士" in s for s in log)


def test_unknown_rating_is_reported():
    _, log = decide(PROFILE, None, [mate("A", 0, 1), mate("B", 11, 1)], [None, 1500])
    assert any("你的分數未知" in s for s in log)
    assert any("A 分數未知" in s for s in log)


def test_raw_profile_on_verified_sample():
    # 規格第 2 節已驗證的 /matches 格式
    m = {"record_no": 1, "participants": [
        {"user_nickname": "QZOXStar", "team": 0, "is_winner": True, "class_type": 30, "skill_branch_type": 1},
        {"user_nickname": "X", "team": 0, "is_winner": True, "class_type": 11, "skill_branch_type": 1},
        {"user_nickname": "Adventurer", "user_no": None, "team": 0, "is_winner": True,
         "class_type": 31, "skill_branch_type": 1},
        {"user_nickname": "E1", "team": 1, "is_winner": False, "class_type": 0, "skill_branch_type": 1},
    ]}
    p = raw_profile([m], "QZOXStar")
    assert p["games"] == 1 and p["my_class"] == [30, 1] and "11:1" in p["class"]


def test_all_hard_reasons_listed():
    # 0 抓＋分差同時成立：兩條都要列出
    v, log = decide(PROFILE, 1700, [mate("A", 31, 1), mate("B", 21, 2)], [1500, 1650])
    assert v == "退出"
    assert any("比你低" in s for s in log) and any("0 抓" in s for s in log)


def test_zero_grab_personal_no_reminder_when_not_worse():
    # 0 抓陣容對這位玩家不吃虧（0 抓影響 +5%）：不提醒，但細節要寫出來
    prof = dict(PROFILE, zero_grab_adj=0.05)
    v, log = decide(prof, 1550, [mate("A", 31, 1), mate("B", 21, 2)], [1520, 1480])
    assert v == "打" and any("不提醒" in s for s in log)


def test_zero_grab_personal_reminds_when_worse():
    v, log = decide(PROFILE, 1550, [mate("A", 31, 1), mate("B", 21, 2)], [1520, 1480])
    assert v == "退出" and "0 抓（提醒" in log[0]


def test_total_headline_follows_what_actually_scored(monkeypatch):
    # 相性計分打開，但扣分全部來自近期勝率（職業沒有相性資料）→ 標題是「近期勝率偏低」不是「相性不佳」
    import solare.advisor as advisor
    from solare.session import headlines
    monkeypatch.setitem(advisor.RULES, "class_score", True)
    monkeypatch.setitem(advisor.HINTS, "recent_wr", True)
    v, log = decide(PROFILE, 1550, [mate("A", 0, 1, wr=0.25), mate("B", 1, 1, wr=0.30)], [1550, 1550])
    assert v == "退出"
    h = " ".join(headlines(v, log))
    assert "近期勝率偏低" in h and "相性不佳" not in h
