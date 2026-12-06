"""隊友名字驗證：每人只查最可能的寫法、查不到才試下一種（最多 2 次），省 API 額度。API 以假資料替代。"""
import threading

import pytest

from solare import advisor as A
from solare import session as S


@pytest.fixture
def api(monkeypatch):
    calls = []
    lock = threading.Lock()

    def install(valid):
        # 模擬 /players（實際驗證過的格式）：近 4 場，前 3 場玩主職業、第 4 場戰士；allies 含本人
        def fake_player(nick, limit):
            with lock:
                calls.append(nick)
            if nick not in valid:
                return None   # 404
            c, b = valid[nick]
            return {"user_nickname": nick, "rank_rating": 1500, "rating_is_estimated": False,
                    "class_type": c, "skill_branch_type": b,
                    "matches": [{"record_no": i, "is_winner": i % 2 == 0, "allies": [
                        {"user_nickname": "別人", "class_type": 30, "skill_branch_type": 1},
                        {"user_nickname": nick, "class_type": c if i < 3 else 0, "skill_branch_type": b}]}
                        for i in range(4)]}
        monkeypatch.setattr(A, "fetch_player", fake_player)
        return calls
    return install


def test_confusable_variants():
    assert S.confusable_variants("BlDNdnippe")[0] == "BIDNdnippe"
    assert S.confusable_variants("辰巳午未") == []          # 中文名字不浪費請求


def test_lookup_tries_one_confusable(api):
    calls = api({"BIDNdnippe": (0, 1)})
    card, _ = S.lookup("BlDNdnippe", [])
    assert card["verified"] and card["nick"] == "BIDNdnippe"
    assert calls == ["BlDNdnippe", "BIDNdnippe"]


def test_one_request_per_player(api):
    calls = api({"天甲": (8, 1), "甲乙丙丁戊己": (9, 2)})
    mates, ratings = S.resolve_teammates([["天甲", "天乙"], ["甲乙丙丁戊己", "甲庚丙丁戊己"]], [])
    assert [m["nick"] for m in mates] == ["天甲", "甲乙丙丁戊己"]
    assert sorted(calls) == sorted(["天甲", "甲乙丙丁戊己"])   # 錯字寫法沒有被查
    assert ratings == [1500, 1500]


def test_second_spelling_only_if_first_fails(api):
    # 實際案例（2026-12-01）：最可能的寫法是「子丑寅卯」（較長），查到就不查「子丑卯」
    calls = api({"TekoWzW": (24, 2), "子丑寅卯": (31, 1)})
    mates, _ = S.resolve_teammates([["子丑寅卯", "子丑卯"], ["TekoWzW"]], [])
    assert {m["nick"] for m in mates} == {"TekoWzW", "子丑寅卯"}
    assert sorted(calls) == sorted(["子丑寅卯", "TekoWzW"])
    # 最可能的寫法查不到 → 第二輪試下一種
    calls = api({"天乙": (8, 1), "X": (0, 1)})
    mates, _ = S.resolve_teammates([["天甲", "天乙"], ["X"]], [])
    assert {m["nick"] for m in mates} == {"天乙", "X"}


def test_max_two_tries_per_player(api):
    calls = api({})
    S.resolve_teammates([["甲甲", "甲乙", "甲丙", "甲丁"]], [])
    assert len(calls) == 2                       # 每人最多 2 次


def test_stop_when_two_found(api):
    calls = api({"甲甲": (0, 1), "乙乙": (0, 1)})
    known = []
    S.resolve_teammates([["甲甲"], ["乙乙"]], known)
    calls.clear()
    S.resolve_teammates([["甲甲"], ["乙乙"], ["雜訊字"]], known)   # 兩位都查到了：雜訊不查
    assert calls == []


def test_partial_then_second_reuses_known(api):
    calls = api({"天乙": (8, 1), "甲乙丙丁戊己": (9, 1)})
    known = []
    mates, _ = S.resolve_teammates([["天乙"]], known)
    assert mates[0]["nick"] == "天乙" and mates[1]["nick"] == "?"
    mates, _ = S.resolve_teammates([["天乙"], ["甲乙丙丁戊己"]], known)
    assert [m["nick"] for m in mates] == ["天乙", "甲乙丙丁戊己"]
    assert calls.count("天乙") == 1


def test_resolve_fills_unverified(api):
    api({"天乙": (8, 1)})
    mates, ratings = S.resolve_teammates([["天乙"], ["某隱藏玩家"]], [])
    assert mates[1]["nick"] == "某隱藏玩家" and mates[1]["verified"] is False
    assert mates[1]["class"] is None and ratings[1] is None


def test_card_most_common_class(api):
    api({"X": (9, 2)})
    card, _ = S.lookup("X", [])
    assert (card["class"], card["branch"]) == (9, 2)
    assert card["share"] == 0.75 and card["class_n"] == 3
    assert card["class_wr"] == pytest.approx(2 / 3)


def test_side_reuses_teammates(api):
    calls = api({"天乙": (8, 1), "阿丙": (15, 1)})
    known = []
    S.resolve_teammates([["天乙"]], known)
    out = S.resolve_side([("天甲", 0.5, ["天甲"]), ("阿丙", 0.56, ["阿丙"])], known)
    assert out[0][0]["nick"] == "天乙"          # 錯字沿用進場時查過的隊友
    assert calls.count("天甲") == 0 and calls.count("阿丙") == 1


def test_manual_fix_survives_second_teammate(api):
    # 使用者回報（2026-11-30）：第一人 OCR 錯字 → 手動改正 → 第二人進場時又被改回錯字、還重查
    calls = api({"申酉": (31, 1), "辰巳午未": (1, 2)})
    known, aliases = [], {}
    mates, _ = S.resolve_teammates(S.apply_aliases([["辰巳午"]], aliases), known)
    assert mates[0]["nick"] == "辰巳午" and not mates[0]["verified"]
    aliases["辰巳午"] = "辰巳午未"
    S.lookup("辰巳午未", known)
    calls.clear()
    mates, _ = S.resolve_teammates(S.apply_aliases([["辰巳午"], ["申酉"]], aliases), known)
    assert [m["nick"] for m in mates] == ["辰巳午未", "申酉"]
    assert calls == ["申酉"]                 # 第一人不重查，只查新來的


def test_lookup_prefers_verified_over_typo(api):
    calls = api({"辰巳午未": (1, 2)})
    known = []
    S.lookup("辰巳午", known)
    S.lookup("辰巳午未", known)
    calls.clear()
    card, _ = S.lookup("辰巳午", known)
    assert card["nick"] == "辰巳午未" and calls == []


def test_similar():
    assert S.similar("天乙", "天甲")
    assert S.similar("甲乙丙丁戊己", "甲丙丁戊己")
    assert not S.similar("天乙", "甲乙丙丁戊己")


def test_blacklist_forces_leave():
    # 使用者回報（2026-12-01）：雷隊友蘭(覺) 相性 +16% 讓規則建議打，但這個人本身很雷
    prof = {"my_class": [30, 1], "zero_grab_adj": 0, "class_adj": {"11:1": [0.16, 26, 55]}, "rating": 1600}
    mates = [{"nick": "雷隊友", "class": 11, "branch": 1, "recent_wr": 0.45, "recent_n": 20},
             {"nick": "隊友己o", "class": 4, "branch": 1, "recent_wr": 0.65, "recent_n": 20}]
    assert S.evaluate(prof, None, mates, [1496, 1523])[0] == "打"
    v, log = S.evaluate(prof, None, mates, [1496, 1523], ["雷隊友"])
    assert v == "退出" and "雷隊友" in log[0]


def test_is_blacklisted():
    assert S.is_blacklisted("BIDNdnippe", ["bidndnippe"])        # 不分大小寫
    assert S.is_blacklisted("金木火", ["金木水"])                  # 3 字以上容許錯一字
    assert not S.is_blacklisted("阿丙", ["小米"])                   # 2 字名不做模糊比對
    assert not S.is_blacklisted("?", ["?"])


def test_evaluate_uses_live_rating():
    prof = {"my_class": [30, 1], "zero_grab_adj": 0, "class_adj": {}, "rating": 1700}
    mates = [{"nick": "A", "class": 0, "branch": 1, "recent_wr": 0.5, "recent_n": 20},
             {"nick": "B", "class": 0, "branch": 1, "recent_wr": 0.5, "recent_n": 20}]
    assert S.evaluate(prof, None, mates, [1390, 1500])[0] == "退出"
    assert S.evaluate(prof, 1530, mates, [1390, 1500])[0] == "打"   # 差 140 < 150


def test_blacklist_keeps_other_reasons():
    prof = {"my_class": [30, 1], "zero_grab_adj": -0.20, "class_adj": {}, "rating": 1600}
    mates = [{"nick": "壞人甲", "class": 31, "branch": 1, "recent_wr": 0.5, "recent_n": 20},
             {"nick": "B", "class": 21, "branch": 2, "recent_wr": 0.5, "recent_n": 20}]
    v, log = S.evaluate(prof, 1600, mates, [1600, 1600], blacklist=["壞人甲"])
    assert v == "退出" and "黑名單" in log[0] and any("0 抓" in s for s in log)


def test_headlines_reminder_only():
    prof = {"my_class": [30, 1], "zero_grab_adj": -0.20, "class_adj": {}, "rating": 1700}
    mates = [{"nick": "壞人甲", "class": 31, "branch": 1, "recent_wr": 0.5, "recent_n": 20},
             {"nick": "B", "class": 21, "branch": 2, "recent_wr": 0.5, "recent_n": 20}]
    v, log = S.evaluate(prof, 1700, mates, [1500, 1700], blacklist=["壞人甲"])
    hs = S.headlines(v, log)
    assert hs == ["你標記過的玩家：壞人甲", "當前隊友分數落差較大，需小心", "當前隊友組合 0 抓技，較為弱勢"]
    assert not any("退" in h for h in hs)          # 只提醒，不出現「退」


def test_headlines_none_when_ok():
    prof = {"my_class": [30, 1], "zero_grab_adj": 0, "class_adj": {}, "rating": 1600}
    mates = [{"nick": "A", "class": 0, "branch": 1, "recent_wr": 0.5, "recent_n": 20},
             {"nick": "B", "class": 0, "branch": 1, "recent_wr": 0.5, "recent_n": 20}]
    v, log = S.evaluate(prof, 1600, mates, [1600, 1600])
    assert v == "打" and S.headlines(v, log) == []


def test_match_mates_pairs_misread_side_names():
    """開打後我方欄 OCR 錯字（差兩個字以上）仍對到等待時確定的隊友；不像的不配，交給 API 查。"""
    from solare import session as S
    mates = [({"nick": "超級ChillDog", "verified": True}, 1700), ({"nick": "甲乙丙丁戊己庚", "verified": True}, 1500)]
    rows = [("甲乙丙丁戊巳庚", 0.45, ["甲乙丙丁戊巳庚"]),
            ("超ÉjChiIIDog", 0.50, ["超ÉjChiIIDog", "超ÉjChIIIDog"]),
            ("完全不同", 0.56, ["完全不同"])]
    assert S.match_mates(rows, mates) == {1: 0, 0: 1}
    assert S.match_mates([("完全不同", 0.5, [])], mates) == {}


def test_manual_lookup_does_not_reuse_similar_id(monkeypatch):
    """這場已查過「甲乙丙丁戊」，使用者手動輸入 ID 很像的「甲乙丙丁己」：要真的去查，不能沿用前一個人。"""
    from solare import advisor as A
    from solare import names
    from solare import session as S
    monkeypatch.setattr(names, "remember_seen", lambda n: None)
    known = [({"nick": "甲乙丙丁戊", "verified": True}, 1500)]
    fetched = []
    monkeypatch.setattr(A, "fetch_player", lambda nick, n: fetched.append(nick) or {
        "user_nickname": nick, "matches": [], "class_type": 1, "skill_branch_type": 1, "rank_rating": 1400})
    card, r = S.lookup("甲乙丙丁己", known, exact=True)
    assert fetched == ["甲乙丙丁己"] and card["nick"] == "甲乙丙丁己"
    assert S.lookup("甲乙丙丁戊", known, exact=True)[0]["nick"] == "甲乙丙丁戊" and len(fetched) == 1   # 同名：沿用
    assert S.find_known(["甲乙丙丁庚"], known)[0]["nick"] in ("甲乙丙丁戊", "甲乙丙丁己")       # OCR 寫法：錯字版仍可沿用


def test_toggle_blacklist_adds_removes_and_keeps_file_entries():
    bl = ["舊雷"]
    assert S.toggle_blacklist(bl, "雷隊友", saved=["手動加的"]) is True
    assert bl == ["舊雷", "手動加的", "雷隊友"]                      # 檔案裡手動加的人也併進來
    assert S.toggle_blacklist(bl, "雷隊友") is False and bl == ["舊雷", "手動加的"]
    assert S.toggle_blacklist(bl, "金木火", saved=["金木水"]) is False   # OCR 錯一字也算同一個人：移除
    assert "金木水" not in bl
