"""場次本機快取：第一次抓滿、之後只抓新的、換季重抓。API 以假資料替代。"""
from solare import advisor as A
from solare import history as H


def make_api(monkeypatch, tmp_path, state):
    monkeypatch.setattr(A, "CACHE_DIR", str(tmp_path))
    calls = []

    def fake_get(path, params):
        calls.append(params["page"])
        allm = state["matches"]                     # 新到舊的 record_no
        i = (params["page"] - 1) * params["limit"]
        page = allm[i:i + params["limit"]]
        return {"season": state["season"], "rank_rating": 1600,
                "pagination": {"has_more": i + params["limit"] < len(allm)},
                "matches": [{"record_no": r, "is_winner": True, "vary_rank_rating": state.get("vary", {}).get(r, 25),
                             "allies": [], "enemies": []} for r in page]}
    monkeypatch.setattr(A, "api_get", fake_get)
    return calls


def test_incremental(monkeypatch, tmp_path):
    state = {"season": 9, "matches": list(range(200, 80, -1))}   # 120 場
    calls = make_api(monkeypatch, tmp_path, state)
    ms, r = H.update("me", 600)
    assert len(ms) == 120 and r == 1600 and calls == [1, 2, 3]
    calls.clear()
    state["matches"] = [202, 201] + state["matches"]            # 新打了 2 場
    ms, _ = H.update("me", 600)
    assert calls == [1] and len(ms) == 122 and ms[0]["record_no"] == 202


def test_new_season_resets(monkeypatch, tmp_path):
    state = {"season": 9, "matches": [10, 9, 8]}
    make_api(monkeypatch, tmp_path, state)
    H.update("me", 600)
    state.update(season=10, matches=[3, 2, 1])
    ms, _ = H.update("me", 600)
    assert [m["record_no"] for m in ms] == [3, 2, 1]


def test_practice_matches_kept_in_cache_but_excluded(monkeypatch, tmp_path):
    # 練習賽（加減分 0）：快取要留著（增量同步靠 record_no 接上），回傳給分析時排除
    state = {"season": 9, "matches": [5, 4, 3], "vary": {4: 0}}
    make_api(monkeypatch, tmp_path, state)
    ms, _ = H.update("me", 600)
    assert [m["record_no"] for m in ms] == [5, 3]
    assert len(H.load("me")["matches"]) == 3
    assert [m["record_no"] for m in H.cached("me")[0]] == [5, 3]
