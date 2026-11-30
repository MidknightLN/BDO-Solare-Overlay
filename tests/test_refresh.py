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
