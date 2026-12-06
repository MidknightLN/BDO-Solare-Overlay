"""自己的資訊（今日戰績、連勝連敗）與開打後對手提示。"""
from datetime import datetime, timedelta, timezone

from solare import session as S


def match(hours_ago, win, vary, now):
    t = (now - timedelta(hours=hours_ago)).astimezone(timezone.utc)
    return {"match_date": t.strftime("%Y-%m-%dT%H:%M:%S.000Z"), "is_winner": win, "vary_rank_rating": vary,
            "allies": [{"user_nickname": "me", "class_type": 30, "skill_branch_type": 1}]}


def test_my_summary_today_and_streak(monkeypatch):
    monkeypatch.setattr(S.A, "REGION", "TW")
    now = datetime(2026, 12, 1, 1, 30, tzinfo=timezone(timedelta(hours=8)))   # 台服凌晨 1:30：「今日」從前一天 5 點算起
    ms = [match(0.2, False, -25, now), match(0.6, False, -24, now), match(1, True, 27, now),
          match(30, True, 30, now)]                  # 新到舊；最後一場是昨天以前
    d = S.my_summary("me", ms, 1550, now=now)
    assert (d["today_n"], d["today_w"], d["today_pts"]) == (3, 1, -22)
    assert d["streak"] == -2 and d["class"] == (30, 1)
    assert (d["recent_n"], d["recent_w"]) == (4, 2)


def card(nick, me=False):
    return {"nick": nick, "class": 0, "branch": 1, "verified": True, **({"me": True} if me else {})}


def test_opponent_hints_high_low_and_protect():
    mine = [(card("隊友甲"), 1500, 0.45), (card("隊友乙"), 1620, 0.5), (card("我", me=True), 1550, 0.56)]
    enemy = [(card("高"), 1700, 0.45), (card("低"), 1400, 0.5), (card("普通"), 1600, 0.56)]
    mi, en = S.opponent_hints(mine, enemy, 1550, gap=150)
    assert en[0][0]["hint"][0].startswith("⚠ 比你高 150")
    assert "可優先針對" in en[1][0]["hint"][0] and "hint" not in en[2][0]
    assert mi[0][0]["hint"][0] == "注意保護" and "hint" not in mi[1][0]   # 隊友甲 1500 是我方最低
    assert "hint" not in mi[2][0]


def test_opponent_hints_protect_self_when_lowest():
    # 兩位隊友都比你高：我方分數最低的是自己 → 標在自己的血條旁「注意自保」（自己那一列可能沒有分數，用 my_rating）
    mine = [(card("隊友甲"), 1650, 0.45), (card("隊友乙"), 1620, 0.5), (card("我", me=True), None, 0.56)]
    mi, _ = S.opponent_hints(mine, [(card("高"), 1800, 0.45)], 1550, gap=150)
    assert mi[2][0]["hint"][0] == "注意自保"
    assert "hint" not in mi[0][0] and "hint" not in mi[1][0]


def test_opponent_hints_no_protect_without_high_enemy():
    mine = [(card("隊友甲"), 1500, 0.45)]
    mi, en = S.opponent_hints(mine, [(card("低"), 1300, 0.5)], 1550, gap=150)
    assert "hint" not in mi[0][0]


def test_opponent_hints_unknown_rating():
    mine = [(card("隊友甲"), 1500, 0.45)]
    assert S.opponent_hints(mine, [(card("高"), 1900, 0.5)], None) == (mine, [(card("高"), 1900, 0.5)])


def test_my_summary_today_follows_server_time_zone(monkeypatch):
    monkeypatch.setattr(S.A, "REGION", "NA")
    now = datetime(2026, 12, 6, 7, 30, tzinfo=timezone.utc)      # 美西 12/05 23:30
    ms = [match(1, True, 20, now), match(3, True, 20, now),      # 美西 22:30、20:30：今日
          match(10, False, -20, now)]                            # 美西 13:30 → 還是 12/05
    assert S.my_summary("me", ms, 1550, now=now)["today_n"] == 3
    now = datetime(2026, 12, 6, 13, 30, tzinfo=timezone.utc)     # 美西 12/06 05:30：換日了
    assert S.my_summary("me", ms, 1550, now=now)["today_n"] == 0
