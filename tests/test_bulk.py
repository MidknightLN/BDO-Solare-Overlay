"""大數據回測：名單依分支分組、場數不夠往後抓、404、暫停、回測判定與報告（假 API、假玩家）。"""
import os

import pytest

from solare import advisor as A
from solare import backtest as BT
from solare import bulk as B


def ranking_players(cls):
    # 每職業 6 人：覺醒 P0..P2、繼承 P3..P5（排行順序）
    return [{"user_nickname": f"C{cls}P{i}", "class_type": cls, "skill_branch_type": 1 if i < 3 else 2,
             "rank_rating": 2000 - i} for i in range(6)]


def player_matches(nick, n):
    cls = int(nick[1:nick.index("P")])
    i = int(nick[nick.index("P") + 1:])
    br = 1 if i < 3 else 2
    out = []
    for k in range(n):
        zero = k % 4 == 0                                   # 每 4 場一場 0 抓，而且都輸
        mates = [(31, 1), (8, 1)] if zero else [(0, 1), (24, 1)]
        out.append({"record_no": 1000 + k, "match_date": f"2026-11-{1 + k // 10:02d}T12:{k % 10 * 5:02d}:00.000Z",
                    "is_winner": (not zero) and k % 2 == 1, "vary_rank_rating": 20,
                    "allies": [{"user_nickname": nick, "class_type": 30 if cls == 30 else cls, "skill_branch_type": br,
                                "rank_rating": 1500, "vary_rank_rating": 20}]
                    + [{"user_nickname": f"m{k}{j}", "class_type": c, "skill_branch_type": b, "rank_rating": 1500,
                        "vary_rank_rating": 20} for j, (c, b) in enumerate(mates)],
                    "enemies": [{"user_nickname": f"e{k}{j}", "class_type": 5, "skill_branch_type": 1,
                                 "rank_rating": 1500, "vary_rank_rating": -20} for j in range(3)]})
    return out


@pytest.fixture
def fake_api(monkeypatch):
    calls = []
    short = {"C30P0", "C30P1"}                             # 這兩人只有 10 場 → 要往後抓

    def api_get(path, params=None, key=None):
        calls.append(path)
        if path == "/ranking":
            return {"players": ranking_players(params["class_type"]), "pagination": {"has_more": False}}
        nick = path.rsplit("/", 1)[1]
        if nick == "C30P4":
            e = A.AdvisorError("HTTP 404")
            e.code = 404
            raise e
        n = 10 if nick in short else 60
        page = params["page"]
        ms = player_matches(nick, n)[(page - 1) * 50: page * 50]
        return {"matches": ms, "season": 9, "pagination": {"has_more": page * 50 < n}}
    monkeypatch.setattr(A, "api_get", api_get)
    monkeypatch.setattr(B, "BULK_PER_MIN", 10 ** 6)        # 測試不等
    monkeypatch.setattr(B, "class_codes", lambda: [30])
    return calls


def test_plan_groups_by_branch_and_fetches_more_when_short(fake_api):
    f = B.Fetcher(per_group=2, per_player=60, max_requests=500)
    assert f.run() == "done"
    plan = B.load_plan()
    assert [p["nick"] for p in plan["groups"]["30:1"]] == ["C30P0", "C30P1", "C30P2"]
    assert [p["nick"] for p in plan["groups"]["30:2"]] == ["C30P3", "C30P4", "C30P5"]
    players = B.load_players()
    assert "C30P2" in players                               # 前 2 名只有 20 場（目標 120）→ 往後抓第 3 名
    assert players["C30P4"] == []                           # 404 記成空的
    assert "C30P5" in players                               # 繼承組第 2 名 404 → 往後抓


def test_resume_does_not_refetch(fake_api):
    B.Fetcher(per_group=2, per_player=60, max_requests=500).run()
    n = len(fake_api)
    assert B.Fetcher(per_group=2, per_player=60, max_requests=500).run() == "done"
    assert len(fake_api) == n                               # 名單、玩家都已存在，不再請求


def test_max_requests_and_cancel(fake_api):
    assert B.Fetcher(per_group=2, per_player=60, max_requests=2).run() == "max"
    f = B.Fetcher(per_group=2, per_player=60, max_requests=500)
    f.cancel.set()
    assert f.run() == "cancel"


def test_pauses_while_overlay_busy(fake_api, monkeypatch):
    states = iter([True, False] + [False] * 1000)
    seen = []
    f = B.Fetcher(per_group=1, per_player=50, max_requests=500, progress=seen.append, paused=lambda: next(states))
    monkeypatch.setattr(f.cancel, "wait", lambda t: False)  # 暫停時不真的等 2 秒
    assert f.run() == "done"
    assert any(d.get("state") == "paused" for d in seen)


def test_backtest_finds_zero_grab_and_report_has_no_names(fake_api, tmp_path):
    B.Fetcher(per_group=2, per_player=60, max_requests=500).run()
    res = BT.analyze()
    g = {x["key"]: x for x in res}
    z = g["30:1"]["rules"]["zero_grab"]
    assert z["n"] > 0 and z["wr"] == 0 and z["diff"] < -0.05
    md, cs = BT.write_reports(res, str(tmp_path))
    text = open(md, encoding="utf-8").read() + open(cs, encoding="utf-8-sig").read()
    assert "C30P" not in text                               # 報告不含玩家名字
    assert os.path.exists(cs)


def test_class_matrix_has_stats_only(fake_api):
    B.Fetcher(per_group=2, per_player=60, max_requests=500).run()
    m = BT.class_matrix(BT.analyze(), season=9)
    assert set(m["mates"]) == {"30:1", "30:2"}
    diff, n = m["mates"]["30:1"]["31:1"]                   # 女巫隊友＝0 抓的場次，都輸
    assert n > 0 and diff < 0
    assert "C30P" not in str(m) and "m0" not in str(m)     # 不含玩家名字


def test_merge_keeps_newest_and_dedupes():
    old = [{"record_no": n, "v": "old"} for n in (5, 4, 3)]
    new = [{"record_no": n, "v": "new"} for n in (7, 6, 5)]
    got = B.merge_matches(old, new, 4)
    assert [m["record_no"] for m in got] == [7, 6, 5, 4] and got[2]["v"] == "new"


def test_update_refetches_each_player_once_per_tag(fake_api):
    B.Fetcher(per_group=2, per_player=60, max_requests=500).run()
    files = [f for f in os.listdir(os.path.join(B.bulk_dir(), "players"))]
    n = len(fake_api)
    assert B.update_players(B.Fetcher(per_player=60, max_requests=500), "t1") == "done"
    assert len(fake_api) - n == len(files) - 1              # 404 的人不重抓，其餘各 1 次
    n = len(fake_api)
    assert B.update_players(B.Fetcher(per_player=60, max_requests=500), "t1") == "done"
    assert len(fake_api) == n                               # 同一個標記：接續時已更新的人跳過
