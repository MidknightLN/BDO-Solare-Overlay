"""每場結束後重算相性：只在有新場次時重建，且只查自己（參考玩家用快取）。"""
from solare import advisor as A
from solare import history as H
from solare import session as S


def test_refresh_only_when_new(monkeypatch):
    state = {"latest": 100}
    updated, built = [], []
    monkeypatch.setattr(H, "latest_record", lambda nick: state["latest"])
    monkeypatch.setattr(H, "update", lambda nick, want: updated.append(nick))
    monkeypatch.setattr(A, "build_profile", lambda *a, **k: built.append(k) or {"nick": "me", "games": 1})
    monkeypatch.setattr(A, "save_profile", lambda p: None)
    prof = {"nick": "me", "params": {"refs": ["r1", "r2"], "total": 600, "min_rating": 1350}}

    assert S.refresh_profile(prof) is None          # API 還沒有新場次
    assert updated == ["me"] and built == []         # 只查自己、不重建

    def new_match(nick, want):
        updated.append(nick)
        state["latest"] = 101
    monkeypatch.setattr(H, "update", new_match)
    assert S.refresh_profile(prof)["games"] == 1
    assert built[0]["offline"] == {"me", "r1", "r2"}  # 重建時全部用快取，不再連網


def test_backoff_schedule():
    import app
    w = app.Worker.__new__(app.Worker)
    assert w.REFRESH_TRIES == len(w.REFRESH_BACKOFF) + 1
    assert list(w.REFRESH_BACKOFF) == sorted(w.REFRESH_BACKOFF)


def test_my_rating_api_fallback_only_when_missing(monkeypatch):
    # 自己的分數：面板讀到或個人檔案有就不查；兩者都沒有才查 API 一次
    import app
    calls = []
    monkeypatch.setattr(A, "fetch_player", lambda nick, limit=20: calls.append(nick) or {"rank_rating": 1555})
    w = app.Worker("me", {"rating": None})
    got = []
    w.my_rating.connect(got.append)
    w._log_event = lambda text: None
    w._fetch_my_rating_if_missing()
    assert calls == ["me"] and w.my_rating_val == 1555 and got == [1555]
    w2 = app.Worker("me", {"rating": 1600})
    w2._fetch_my_rating_if_missing()
    assert calls == ["me"]                            # 已有分數：不查


def test_refetch_enemy_keeps_icon_class(monkeypatch):
    # 開打後修改對手名字：重查這個人，職業仍以隊伍欄圖示為準，重新送出雙方資料（畫布與懸浮面板更新）
    import app
    w = app.Worker("me", {"rating": 1600})
    w._log_event = lambda text: None
    old = {"nick": "敵方乙丁", "class": 26, "branch": None, "class_src": "icon", "verified": False}
    w.sides_state = [[], [(old, None, 0.5)], (0, 0, 1920, 1080, 0.8), "left"]
    monkeypatch.setattr(S, "lookup", lambda nick, known, progress=None, **kw: (
        {"nick": nick, "class": 9, "branch": 2, "verified": True, "recent": [(26, 1, True), (9, 2, False)]}, 1800))
    got = []
    w.sides_ready.connect(lambda mine, enemy, geom, side: got.append(enemy))
    w.refetch_enemy(0, "敵方乙")
    card, rating, y = got[-1][0]
    assert card["nick"] == "敵方乙" and card["class"] == 26 and card["branch"] == 1 and rating == 1800 and y == 0.5
    assert card["hint"][0].startswith("⚠")                      # 比你高 200 → 對手提示重算
