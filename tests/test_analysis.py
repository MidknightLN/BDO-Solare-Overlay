"""對戰分析：篩選、總覽、職業表、0 抓、連續遊玩。（假資料，不含真實玩家）"""
from datetime import date

import pytest

from solare import analysis as AN

ME = "TestUser"


def p(nick, cls, br=1, rating=None):
    return {"user_nickname": nick, "class_type": cls, "skill_branch_type": br, "rank_rating": rating}


def match(no, when, win, vary, my_cls, mates, enemies=(), my_rating=1500):
    """when：本地時間字串 → 存成 UTC（測試機時區不影響：local_time 會轉回來）。"""
    from datetime import datetime
    t = datetime.fromisoformat(when).astimezone().astimezone(tz=None)
    utc = t.astimezone(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return {"record_no": no, "match_date": utc, "is_winner": win, "vary_rank_rating": vary,
            "allies": [p(ME, *my_cls, rating=my_rating)] + [p(f"M{no}{i}", *c) for i, c in enumerate(mates)],
            "enemies": [p(f"E{no}{i}", *c) for i, c in enumerate(enemies)]}


@pytest.fixture(autouse=True)
def no_matrix(monkeypatch):
    """預設不用大數據相性表（測試結果不受附在程式裡的表影響）。"""
    from solare import advisor as A
    monkeypatch.setattr(A, "_MATRIX", {A.REGION: {}})


@pytest.fixture
def ms():
    return [
        match(1, "2026-11-01 20:00", True, 20, (30, 1), [(0, 1), (8, 1)], [(5, 1)], 1500),
        match(2, "2026-11-01 20:15", False, -20, (30, 1), [(8, 1), (8, 1)], [(5, 1)], 1480),   # 兩位魔女算一次
        match(3, "2026-11-01 23:00", True, 25, (31, 1), [(0, 1), (0, 2)], [(1, 1)], 1505),     # 新的一輪
        match(4, "2026-11-03 21:00", False, -25, (30, 1), [(8, 1), (31, 1)], [(5, 1)], 1480),  # 0 抓（羽士、魔女、女巫）
    ]


def test_filter_by_class_rating_and_date(ms):
    assert len(AN.filter_matches(ms, ME, cls=(30, 1))) == 3
    assert [m["record_no"] for m in AN.filter_matches(ms, ME, min_rating=1490)] == [2, 4]   # 開打前分數：1480、1500、1480、1505
    assert len(AN.filter_matches(ms, ME, start=date(2026, 11, 2))) == 1


def test_overview(ms):
    ov = AN.overview(ms, ME)
    assert (ov["n"], ov["w"], ov["pts"]) == (4, 2, 0)
    assert [r for _, r in ov["series"]] == [1500, 1480, 1505, 1480]


def test_class_table_counts_once_per_match(ms):
    rows = {(r["cls"], r["branch"]): r for r in AN.class_table(ms, ME, "allies", k=10)}
    sor = rows[(8, 1)]
    assert sor["n"] == 3 and sor["w"] == 1
    assert sor["diff"] == pytest.approx(1 / 3 - 0.5)
    assert sor["adj"] == pytest.approx(sor["diff"] * 3 / 13)
    assert rows[(0, 1)]["n"] == 2 and rows[(0, 1)]["wr"] == 1.0
    enemy = {(r["cls"], r["branch"]): r for r in AN.class_table(ms, ME, "enemies", k=10)}
    assert enemy[(5, 1)]["n"] == 3


def test_confidence_levels():
    assert AN.confidence(2, 10)[1] == "low"
    assert AN.confidence(6, 10)[1] == "mid"
    assert AN.confidence(20, 10)[1] == "high"


def test_zero_grab(ms):
    z = AN.zero_grab(ms, ME)
    assert z["zero"] == (2, 0) and z["grab"] == (2, 2)     # 第 2、4 場我方沒有抓技


def test_sessions(ms):
    s = {b: (n, w) for b, n, w in AN.sessions(ms)}
    assert s[(1, 5)] == (4, 2)                             # 每輪都只打 1～2 場


def test_rule_effects(ms, monkeypatch):
    from solare import advisor as A
    monkeypatch.setitem(A.RULES, "shrink_k", 10)
    r = {x["key"]: x for x in AN.rule_effects(ms, ME)}
    assert set(r) == {"rating_gap", "zero_grab", "session6", "two_losses", "enemy_more2", "enemy_three"}
    z = r["zero_grab"]
    assert (z["n"], z["w"]) == (2, 0) and z["verdict"] == "few"        # 只有 2 場：樣本不足
    assert z["diff"] == pytest.approx(-0.5) and z["adj"] == pytest.approx(-0.5 * 2 / 12)
    assert r["two_losses"]["n"] == 0                                    # 沒有連輸兩場後的場次
    assert r["rating_gap"]["n"] == 0                                    # 假資料隊友沒有分數 → 不計入
    assert r["enemy_more2"]["when"] == "match"


def test_rule_verdict_effective(monkeypatch):
    from solare import advisor as A
    monkeypatch.setitem(A.RULES, "shrink_k", 10)
    games = [match(i, f"2026-11-{1 + i // 3:02d} 20:{(i % 3) * 10:02d}", i % 2 == 0, 0, (30, 1),
                   [(0, 1), (8, 1)] if i < 30 else [(31, 1), (8, 1)]) for i in range(60)]
    for g in games[30:]:                                                # 後 30 場 0 抓，全輸
        g["is_winner"] = False
    r = {x["key"]: x for x in AN.rule_effects(games, ME)}
    assert r["zero_grab"]["n"] == 30 and r["zero_grab"]["verdict"] == "effective"


def test_class_table_shrinks_toward_big_data(ms, monkeypatch):
    from solare import advisor as A
    monkeypatch.setattr(A, "_MATRIX", {A.REGION: {"mates": {"30:1": {"8:1": [0.10, 90]}}}})
    rows = {(r["cls"], r["branch"]): r for r in AN.class_table(ms, ME, "allies", k=10)}
    sor = rows[(8, 1)]                                     # 3 場都是我用羽士(覺)，都有大數據值
    assert sor["big"] == pytest.approx(0.10)
    assert sor["adj"] == pytest.approx(sor["diff"] * 3 / 13)   # 隊友：只往 0 收斂，大數據只列參考
    assert rows[(0, 1)]["big"] is None
    monkeypatch.setattr(A, "_MATRIX", {A.REGION: {"enemies": {"30:1": {k: [0.10, 90] for k in ("5:1", "31:1", "23:1")}}}})
    for r in AN.class_table(ms, ME, "enemies", k=10):      # 對手：往大數據收斂
        if r["n"] and r["big"] is not None:
            prior = 0.10 * 90 / 100
            assert r["adj"] == pytest.approx((r["diff"] * r["n"] + prior * 10) / (r["n"] + 10))


def test_alt_effect_from_decision_log(ms, monkeypatch):
    """練角（個人）：判斷紀錄記下的 class_recent 對回場次勝負；門檻改了直接重算。"""
    from solare import advisor as A
    def entry(t, nicks, counts):
        return {"time": t, "outcome": "打", "mates": [{"nick": n, "class_recent": c} for n, c in zip(nicks, counts)]}
    log = [entry("2026-11-01 19:58:00", ["M10", "M11"], [1, 15]),     # 第 1 場（勝）：一位只玩 1 場
           entry("2026-11-01 20:13:00", ["M20", "M21"], [3, None]),   # 第 2 場（敗）：3 場
           entry("2026-11-03 20:58:00", ["M40", "M41"], [None, None]),  # 沒記到 → 不算
           entry("2026-11-05 20:00:00", ["X", "Y"], [0, 0])]          # 對不到場次 → 不算
    r = AN.alt_effect(ms, ME, log, max_n=2, k=0)
    assert (r["n"], r["w"], r["known"]) == (1, 1, 2) and r["verdict"] == "few"
    monkeypatch.setitem(A.RULES, "alt_max", 3)
    r = AN.alt_effect(ms, ME, log, k=0)
    assert (r["n"], r["w"]) == (2, 1) and r["diff"] == pytest.approx(0.5 - 0.5)


def test_alt_effect_uses_backfill_counts(ms):
    """回補結果優先；判斷紀錄只補回補沒有的場次。"""
    log = [{"time": "2026-11-01 19:58:00", "outcome": "打",
            "mates": [{"nick": "M10", "class_recent": 15}, {"nick": "M11", "class_recent": 15}]}]
    counts = {"1": [0, None], "4": [12, 1], "3": [None, None]}
    r = AN.alt_effect(ms, ME, log, max_n=2, k=0, counts=counts)
    assert (r["n"], r["w"], r["known"]) == (2, 1, 2)          # 第 1 場（勝）與第 4 場（敗）


def _band_match(no, rating, dmg, cc=10, win=True, nick="TestUser"):
    vary = 20 if win else -20
    p = {"user_nickname": nick, "class_type": 30, "skill_branch_type": 1, "damage_done": dmg, "damage_taken": 50000,
         "kill_count": 1, "death_count": 1, "cc_applied_count": cc, "rank_rating": rating + vary, "vary_rank_rating": vary}
    mate = dict(p, user_nickname="隊友甲", death_count=2)
    enemy = dict(p, user_nickname="對手甲", rank_rating=rating + 30, vary_rank_rating=-vary)
    return {"record_no": no, "is_winner": win, "vary_rank_rating": vary, "play_time_seconds": 600,
            "match_date": "2026-12-01T12:00:00.000Z", "allies": [p, mate], "enemies": [enemy]}


def test_rating_bands_time_weighted():
    """長短場混在一起：每分鐘的數字＝總量 ÷ 總分鐘，不是每場平均。"""
    from solare import analysis as AN
    short, long_ = _band_match(1, 1450, 60000), _band_match(2, 1450, 100000)
    short["play_time_seconds"], long_["play_time_seconds"] = 120, 600      # 2 分鐘 30k/分、10 分鐘 10k/分
    r = AN.rating_bands([short, long_], "TestUser")[0]
    assert r["dpm"] == pytest.approx(160000 / 12) and r["avg_min"] == 6
    assert r["ccm"] == pytest.approx(20 / 12)


def test_rating_bands_and_trend():
    from solare import analysis as AN
    ms = ([_band_match(i, 1450, 180000) for i in range(10)] + [_band_match(20 + i, 1650, 165000) for i in range(6)]
          + [_band_match(40 + i, 1720, 170000, win=False) for i in range(5)])
    rows = AN.rating_bands(ms, "TestUser")
    assert [r["band"] for r in rows] == [1400, 1600, 1700]
    r17 = rows[2]
    assert r17["n"] == 5 and r17["dpm"] == 17000 and r17["wr"] == 0 and r17["mate_d"] == 2 and r17["opp"] == 1730
    tr = AN.band_trend(rows, 1700)
    b, avg, rel = tr["below"]
    assert b == 1700 and avg == pytest.approx((18000 * 10 + 16500 * 6) / 16) and rel < 0
    assert tr["prev"][0] == 1600 and tr["prev"][2] == pytest.approx(17000 / 16500 - 1)
    assert AN.band_trend(rows, 1500) is None


def test_trend_text_but():
    from solare.mainwin import trend_text
    tr = {"band": 1700, "n": 14, "dpm": 17500, "below": (1700, 17400, 0.006), "prev": (1600, 19000, -0.08)}
    t = trend_text(tr)
    assert "有達到 1700 分以前的平均" in t and "，但比 1600 分段" in t and "低 8%" in t


def test_peak_rating():
    from solare import analysis as AN
    ms = [_band_match(1, 1600, 1), _band_match(2, 1700, 1), _band_match(3, 1650, 1, win=False)]
    ms[1]["match_date"] = "2026-12-02T12:00:00.000Z"
    r, when = AN.peak(ms, "TestUser")
    assert r == 1720 and when.day in (2, 3)        # 賽後分數 = 開打前 + 20；日期依本地時區
    assert AN.peak([], "TestUser") is None


def test_game_day_counts_after_midnight_as_previous_day(monkeypatch):
    at = lambda s: {"match_date": s}                                        # API 是 UTC
    monkeypatch.setattr(AN.A, "REGION", "TW")
    assert AN.game_day(at("2026-12-05T16:40:00Z")) == date(2026, 12, 5)     # 台服凌晨 0:40 收場：算前一天
    assert AN.game_day(at("2026-12-06T09:10:00Z")) == date(2026, 12, 6)     # 台服 17:10
    monkeypatch.setattr(AN.A, "REGION", "NA")
    assert AN.game_day(at("2026-12-06T07:30:00Z")) == date(2026, 12, 5)     # 美西 23:30：還是 12/05
    assert AN.game_day(at("2026-12-06T16:00:00Z")) == date(2026, 12, 6)     # 美西 08:00
    monkeypatch.setattr(AN.A, "REGION", "EU")
    assert AN.game_day(at("2026-12-06T04:59:00Z")) == date(2026, 12, 5)
    assert AN.game_day(at("2026-12-06T05:00:00Z")) == date(2026, 12, 6)


def test_decision_match_long_match_and_earliest():
    from datetime import datetime, timedelta, timezone
    t0 = datetime(2026, 12, 5, 19, 21)
    game = lambda no, mins, names: {"record_no": no, "allies": [{"user_nickname": n} for n in names],
                                    "match_date": (t0 + timedelta(minutes=mins)).astimezone(timezone.utc)
                                    .isoformat().replace("+00:00", "Z")}
    entry = {"time": t0.strftime("%Y-%m-%d %H:%M:%S"), "mates": [{"nick": "隊友甲"}, {"nick": "隊友乙"}]}
    long_one = game(1, 27, [ME, "隊友甲", "隊友乙"])                  # 打了 13 分半的長場次：離場後才出現在 API
    other = game(2, 12, [ME, "路人甲", "路人乙"])                     # 時間更近但隊友對不上
    later = game(3, 39, [ME, "隊友甲", "隊友乙"])                     # 同一組隊友的下一場
    assert AN.decision_match(entry, [later, other, long_one])["record_no"] == 1
