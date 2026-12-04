"""練角提醒：這場的職業在近期場次中很少出現（隊友提醒、對手血條旁標示、大數據回測）。"""
from solare import advisor as A
from solare import backtest as BT
from solare import session as S
from solare.advisor import decide

PROFILE = {"my_class": [30, 1], "zero_grab_adj": 0.0, "class_adj": {}}


def recent(main, other=None, n_other=0, total=20):
    """近期場次 (職業, 分支, 勝負)：主職業 total-n_other 場、other 職業 n_other 場。"""
    return [(main, 1, True)] * (total - n_other) + [(other, 1, False)] * n_other


def mate(nick, c, rows):
    return {"nick": nick, "class": c, "branch": 1, "recent_wr": 0.5, "recent_n": len(rows), "recent": rows}


def test_alt_games_threshold():
    assert A.alt_games(mate("A", 4, recent(0, 4, 2))) == 2        # 遊俠近 20 場只玩 2 場 → 練角
    assert A.alt_games(mate("A", 4, recent(0, 4, 0))) == 0        # 完全沒玩過
    assert A.alt_games(mate("A", 4, recent(0, 4, 3))) is None     # 3 場：超過門檻
    assert A.alt_games(mate("A", 0, recent(0, 4, 2))) is None     # 主職業
    assert A.alt_games(mate("A", 4, recent(0, 4, 0, total=9))) is None   # 近期場次太少不判斷
    assert A.alt_games({"nick": "A", "class": 4}) is None          # 沒有近期紀錄


def test_decide_reminds_alt_teammate():
    mates = [mate("練角的", 4, recent(0, 4, 1)), mate("正常", 11, recent(11))]
    v, log = decide(PROFILE, 1500, mates, [1500, 1500])
    assert v == "退出"
    alt = [s for s in log if getattr(s, "tag", None) == "alt_class"]
    assert len(alt) == 1 and "練角的" in alt[0] and "1 場" in alt[0]
    assert "當前隊友可能在練角，需小心" in S.headlines(v, log)


def test_decide_alt_hint_off():
    old = A.HINTS["alt_class"]
    A.HINTS["alt_class"] = False
    try:
        _, log = decide(PROFILE, 1500, [mate("練角的", 4, recent(0, 4, 1)), mate("正常", 11, recent(11))],
                        [1500, 1500])
        assert not any(getattr(s, "tag", None) == "alt_class" for s in log)
    finally:
        A.HINTS["alt_class"] = old


def test_opponent_alt_hint():
    alt = mate("練角對手", 4, recent(0, 4, 2))
    enemy = [(alt, 1550, 0.4), (mate("普通", 11, recent(11)), 1550, 0.5)]
    _, en = S.opponent_hints([], enemy, 1550, gap=150)
    assert en[0][0]["hint"][0].startswith("練角？") and "hint" not in en[1][0]
    # 同時比你低很多：兩個提示接在一起
    _, en = S.opponent_hints([], [(alt, 1300, 0.4)], 1550, gap=150)
    assert "可優先針對" in en[0][0]["hint"][0] and "練角？" in en[0][0]["hint"][0]
    # 自己的分數未知時仍標練角
    _, en = S.opponent_hints([], [(alt, 1550, 0.4)], None)
    assert en[0][0]["hint"][0].startswith("練角？")
    _, en = S.opponent_hints([], [(alt, 1550, 0.4)], 1550, alt=False)
    assert "hint" not in en[0][0]


def test_alt_class_effect_backtest():
    def m(no, cls, win):
        return {"record_no": no, "is_winner": win, "vary_rank_rating": 10,
                "allies": [{"user_nickname": "甲", "class_type": cls}]}
    # 前 20 場主職業全勝，接著 2 場新職業全敗
    ms = [m(i, 0, True) for i in range(20)] + [m(20, 4, False), m(21, 4, False)]
    r = BT.alt_class_effect({"甲": ms})
    assert r["n"] == 2 and r["wr"] == 0.0 and r["diff"] < -0.9
    assert BT.alt_class_effect({"甲": ms[:20]}) is None


def test_alt_threshold_follows_setting(monkeypatch):
    """門檻可調：改成 4 場後，近 20 場玩 3 場也算練角。"""
    monkeypatch.setitem(A.RULES, "alt_max", 4)
    assert A.alt_games(mate("A", 4, recent(0, 4, 3))) == 3
    assert A.class_recent_count(mate("A", 4, recent(0, 4, 7))) == 7      # 記錄用：原始次數，不看門檻
    assert A.class_recent_count(mate("A", 4, recent(0, 4, 0, total=9))) is None


def test_alt_big_by_threshold(monkeypatch):
    """大數據依目前門檻取值；舊格式只有門檻 2 的結果。"""
    rules = {"alt_class": {"n": 10, "wr": 0.4, "diff": -0.07},
             "alt_class_by_max": {"2": {"n": 10, "wr": 0.4, "diff": -0.07}, "4": {"n": 20, "wr": 0.45, "diff": -0.05}}}
    monkeypatch.setattr(A, "_MATRIX", {A.REGION: {"rules": rules}})
    monkeypatch.setitem(A.RULES, "alt_max", 4)
    assert A.alt_big()["n"] == 20 and A.alt_big(3) is None
    monkeypatch.setattr(A, "_MATRIX", {A.REGION: {"rules": {"alt_class": rules["alt_class"]}}})
    assert A.alt_big(2)["n"] == 10 and A.alt_big(4) is None


def test_alt_rules_every_threshold():
    """大數據：每個可選門檻都算；門檻越寬觸發場數越多。"""
    def m(no, cls, win):
        return {"record_no": no, "is_winner": win, "vary_rank_rating": 10,
                "allies": [{"user_nickname": "某人", "class_type": cls}]}
    ms = [m(i, 0, i % 2 == 0) for i in range(25)] + [m(25 + i, 4, False) for i in range(6)]
    r = BT.alt_rules({"某人": ms})
    assert set(r["alt_class_by_max"]) == {str(k) for k in A.ALT_MAX_RANGE}
    ns = [r["alt_class_by_max"][str(k)]["n"] for k in A.ALT_MAX_RANGE]
    assert ns == sorted(ns) and r["alt_class"] == r["alt_class_by_max"]["2"]
