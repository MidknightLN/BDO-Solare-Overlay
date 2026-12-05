"""複盤：每個人這場 vs 他自己同職業、同分段的平常數字（假資料，不含真實玩家）。"""
import pytest

from solare import advisor as A
from solare import review as RV
from solare import session as S

ME = "TestUser"


def match(no, allies, enemies=(), win=True, minutes=10, rating=1520):
    """allies／enemies：[(名字, 職業, 傷害, 殺, 死)]；rating＝每個人開打前的分數。"""
    vary = 20 if win else -20

    def p(n, c, dmg, k, d):
        return {"user_nickname": n, "class_type": c, "skill_branch_type": 1, "damage_done": dmg,
                "kill_count": k, "death_count": d, "cc_applied_count": 5, "is_winner": win,
                "rank_rating": rating + vary, "vary_rank_rating": vary}
    return {"record_no": no, "is_winner": win, "vary_rank_rating": vary, "play_time_seconds": minutes * 60,
            "match_date": "2026-12-01T12:00:00.000Z",
            "allies": [p(*a) for a in allies], "enemies": [p(*e) for e in enemies]}


@pytest.fixture(autouse=True)
def tmp_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "CACHE_DIR", str(tmp_path))


def history_of(nick, cls, n, dmg=200000, deaths=2, start=1, rating=1520):
    return [match(start + i, [(nick, cls, dmg, 2, deaths)], rating=rating) for i in range(n)]


def test_norms_per_class_and_few():
    ms = history_of("隊友甲", 8, 6) + history_of("隊友甲", 31, 2, dmg=100000, start=50)
    n = RV.norms_from_matches("隊友甲", ms)
    assert n["8:1"]["n"] == 6 and n["8:1"]["dpm"] == pytest.approx(20000) and RV.enough(n["8:1"])
    assert n["31:1"]["n"] == 2 and not RV.enough(n["31:1"])          # 同職業太少：數據不足


def test_snapshot_only_before_that_match():
    RV.remember("隊友甲", history_of("隊友甲", 8, 6))                   # 最新一場 6
    RV.remember("隊友甲", history_of("隊友甲", 8, 6, dmg=400000, start=7))   # 最新一場 12
    store = RV.load()
    assert RV.norm_for(store, "隊友甲", (8, 1), 10)["dpm"] == pytest.approx(20000)   # 第 10 場：只能用第 6 場前抓的
    assert RV.norm_for(store, "隊友甲", (8, 1), 13)["dpm"] == pytest.approx(40000)
    assert RV.norm_for(store, "隊友甲", (8, 1), 5) is None


def test_review_match_flags_low_and_few():
    mine = history_of(ME, 30, 10)
    RV.remember("隊友甲", history_of("隊友甲", 8, 6))
    RV.remember("隊友乙", history_of("隊友乙", 12, 2))
    m = match(100, [(ME, 30, 210000, 2, 2), ("隊友甲", 8, 100000, 0, 4), ("隊友乙", 12, 150000, 1, 1)],
              [("對手甲", 5, 150000, 1, 1)], win=False)
    rv = {r["nick"]: r for r in RV.review_match(m, ME, mine + [m])}
    assert rv[ME]["side"] == "me" and rv[ME]["flag"] is None and rv[ME]["rel"] == pytest.approx(0.05)
    assert rv["隊友甲"]["flag"] == "low" and rv["隊友甲"]["rel"] == pytest.approx(-0.5) and rv["隊友甲"]["dd"] == 2
    assert rv["隊友乙"]["norm"]["n"] == 2 and rv["隊友乙"]["rel"] is None          # 數據不足：不比
    assert rv["對手甲"]["side"] == "enemy" and rv["對手甲"]["norm"] is None        # 沒查過
    sm = RV.summary([m], ME, mine + [m])
    assert sm["me"]["n"] == 1 and sm["mate"]["n"] == 1 and sm["mate"]["low"] == 1


def test_band_norm_vs_all():
    """1500 分段平常 20k、1600 分段平常 10k：1600 分的這場 12k → 比同分段高、比整體低。"""
    mine = history_of(ME, 30, 6, dmg=200000, rating=1550) + history_of(ME, 30, 6, dmg=100000, start=20, rating=1650)
    RV.remember("隊友甲", history_of("隊友甲", 8, 6, rating=1450))       # 只在 1400 分段打過
    m = match(100, [(ME, 30, 120000, 2, 2), ("隊友甲", 8, 200000, 2, 2)], rating=1680)
    rv = {r["nick"]: r for r in RV.review_match(m, ME, mine + [m])}
    assert rv[ME]["stats"]["band"] == 1600
    assert rv[ME]["norm"]["dpm"] == pytest.approx(10000) and rv[ME]["rel"] == pytest.approx(0.2)
    assert rv[ME]["norm_all"]["dpm"] == pytest.approx(15000) and rv[ME]["rel_all"] == pytest.approx(-0.2)
    assert rv["隊友甲"]["norm"] is None and rv["隊友甲"]["rel_all"] == pytest.approx(0)   # 沒有這個分段：只有整體


def test_lookup_fetches_50_uses_20_for_recent(monkeypatch):
    """查一次 50 場：近期勝率只看前 20 場，其餘存成複盤的平常數字。"""
    monkeypatch.setattr("solare.names.remember_seen", lambda n: None)
    ms = [match(100 - i, [("隊友甲", 8, 200000, 2, 2)], win=i < 5) for i in range(50)]
    asked = []
    monkeypatch.setattr(A, "fetch_player", lambda nick, n: asked.append(n) or {"user_nickname": nick, "matches": ms})
    card, _ = S.lookup("隊友甲", [])
    assert asked == [RV.FETCH_N] and card["recent_n"] == A.RULES["recent_n"] and card["recent_wr"] == 5 / 20
    assert RV.load()["隊友甲"][0]["norms"]["8:1"]["n"] == 50


def test_norm_dpm_time_weighted():
    ms = [match(1, [("某人", 21, 60000, 1, 1)], minutes=2), match(2, [("某人", 21, 100000, 1, 1)], minutes=10)]
    n = RV.norms_from_matches("某人", ms)[RV.key((21, 1))]
    assert n["n"] == 2 and n["dpm"] == pytest.approx(160000 / 12, abs=0.01)
