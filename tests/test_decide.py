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


def test_score_leave():
    # 女巫(覺) -1、梅花… 改用有抓的劣勢組合：女巫沒抓，所以配一位有抓但近期勝率低的
    v, log = decide(PROFILE, 1550,
                    [mate("A", 31, 1, wr=0.30), mate("B", 0, 1)], [1500, 1500])
    assert v == "退出"  # 女巫相性 -1 + 近期勝率低 -1 = -2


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
