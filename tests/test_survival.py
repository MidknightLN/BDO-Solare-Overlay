from datetime import datetime, timedelta, timezone

import numpy as np

from solare import layout as L
from solare import review as RV
from solare import survival as SV


def side_img(lay, region, fills):
    """假的隊伍欄截圖：三列血條，fills = 三列血量比例。"""
    x1, y1, x2, y2 = region
    h = int(lay.h * y2) - int(lay.h * y1)
    w = int(lay.w * x2) - int(lay.w * x1)
    img = np.full((h, w, 3), 25, np.uint8)
    for slot, f in zip(lay.slots, fills):
        c = int(slot * lay.h - y1 * lay.h + 18 * lay.s)
        n = int(SV.BAR_FULL * lay.s * f)
        img[c - 4:c + 4, 20:20 + n] = (35, 45, 180)      # BGR 紅
    return img


def test_bar_counts_reads_fill():
    for s in (1.0, 0.7):
        lay = L.Layout(2560, 1369, s)
        got = SV.bar_counts(side_img(lay, lay.side_left, (1.0, 0.5, 0.0)), lay.side_left, lay)
        full = SV.BAR_FULL * s
        assert abs(got[0] - full) <= 2 and abs(got[1] - full / 2) <= 2 and got[2] == 0


def seq(rows):
    """[(秒, 6 個血量比例)] → 紅色像素數樣本。"""
    return [(t, [int(f * SV.BAR_FULL) for f in fs]) for t, fs in rows]


def test_analyze_rounds_and_alive():
    full = [1.0] * 6
    rows = []
    for t in range(0, 41):                     # 第 1 回合：0~9 秒準備倒數（全員滿血），第 10 秒開打
        f = list(full)
        if t >= 10:
            f[5] = 0.6                         # 右下被打
        if t >= 20:
            f[0] = 0.0                         # 左上第 20 秒倒下（開打後 10 秒）
        if t >= 30:
            f[3] = f[4] = f[5] = 0.0           # 右邊三人第 30 秒全倒 → 回合結束
        rows.append((t, f))
    for t in range(41, 71):                    # 第 2 回合：41~45 準備，第 46 秒開打，左中第 56 秒倒下
        f = list(full)
        if t >= 46:
            f[2] = 0.5
        if t >= 56:
            f[1] = 0.05                        # 倒下的列還有一點紅色（聊天文字、外框）
        rows.append((t, f))
    res = SV.analyze(seq(rows))
    assert len(res["rounds"]) == 2
    r1, r2 = res["rounds"]
    assert r1["start"] == 10 and r1["dead_at"][0] == 10 and r1["dead_at"][3] == 20 and r1["len"] == 20
    assert r2["start"] == 46 and r2["dead_at"][1] == 10
    assert res["total"] == 20 + 24                     # 準備倒數、全倒後的空檔都不算
    assert res["alive"][0] == 10 + 24 and res["alive"][1] == 20 + 10
    assert res["alive"][2] == res["total"]


def test_analyze_low_hp_is_not_death():
    rows = [(t, [0.0 if t in (5, 6) else (0.5 if t >= 1 else 1.0)] + [1.0] * 5) for t in range(10)]
    res = SV.analyze(seq(rows))
    assert res["rounds"][0]["dead_at"][0] is None and len(res["rounds"]) == 1   # 只低 2 秒：不算倒下


def test_analyze_slow_recovery_is_not_death():
    hp = [1.0, 0.6, 0.03, 0.03, 0.03, 0.03, 0.15, 0.25, 0.35, 0.45, 0.55, 0.6]    # 殘血幾秒後慢慢補回來
    rows = [(t, [hp[t]] + [1.0] * 4 + [0.5]) for t in range(len(hp))]
    res = SV.analyze(seq(rows))
    assert len(res["rounds"]) == 1 and res["rounds"][0]["dead_at"][0] is None
    assert res["alive"][0] == res["total"]


def test_analyze_absent_and_last_death_before_switch():
    rows = []
    for t in range(12):                                # 左下開打時血條就是空的（斷線）
        rows.append((t, [1.0, 0.6 if t >= 2 else 1.0, 0.0] + [1.0] * 3))
    for t in range(12, 16):                            # 右邊三人倒下，最後一人只空 2 秒畫面就切到下一回合
        rows.append((t, [1.0, 0.6, 0.0, 0.0, 0.0, 0.0 if t >= 14 else 0.5]))
    rows += [(t, [1.0] * 6) for t in range(16, 18)]
    res = SV.analyze(seq(rows))
    r = res["rounds"][0]
    assert r["absent"] == [False, False, True, False, False, False]
    assert r["dead_at"][2] is None and r["dead_at"][5] == 12 and r["len"] == 12


def test_analyze_last_one_down_for_one_sample():
    rows = [(0, [1.0] * 6), (1, [1.0] * 5 + [0.5])]
    rows += [(t, [1.0] * 3 + [0.0, 0.0, 0.5]) for t in range(2, 6)]
    rows += [(6, [1.0] * 3 + [0.0, 0.0, 0.0]), (30, [1.0] * 6)]       # 最後一人只空 1 筆，畫面就切到下一回合
    r = SV.analyze(seq(rows))["rounds"][0]
    assert r["dead_at"][3:] == [1, 1, 5]


def test_analyze_skips_gaps():
    rows = [(t, [0.5 if t >= 0 else 1.0] + [1.0] * 5) for t in (-1, 0, 1, 2, 10, 11)]     # 第 0 秒開打；2→10 遊戲在背景
    assert SV.analyze(seq(rows))["total"] == 3


def test_analyze_ignores_rounds_that_never_start():
    rows = [(t, [1.0] * 6) for t in range(20)]              # 結算畫面等：一直全員滿血
    assert SV.analyze(seq(rows)) == {"rounds": [], "alive": [0.0] * 6, "total": 0.0}


def test_death_order():
    d = [12, 5, 30, None, 8, 8]                  # 雙方一起排：5 → 8、8（同一秒）→ 12 → 30；右上活著
    assert [SV.death_order(d, i) for i in range(6)] == [4, 1, 5, None, 2, 2]


def fake_match(end):
    p = lambda n, dmg: {"user_nickname": n, "class_type": 30, "skill_branch_type": 1, "kill_count": 1,
                        "death_count": 1, "cc_applied_count": 5, "damage_done": dmg}
    return {"record_no": 5, "match_date": end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "play_time_seconds": 120, "vary_rank_rating": 10, "is_winner": True,
            "allies": [p("我自己", 120000), p("隊友甲", 60000), p("隊友乙", 60000)],
            "enemies": [p("對手甲", 1), p("對手乙", 1), p("對手丙", 1)]}


def test_for_match_and_review_dpm_alive():
    end = datetime.now()
    rows = [(t, [0.5 if t >= 0 else 1.0, 0.0 if t >= 30 else 1.0] + [1.0] * 4) for t in range(-1, 61)]
    rec = {"end": end.isoformat(), "scale": 1.0, "mine_side": "left",
           "names": {"left": [["我自已"], ["隊友甲"], ["隊友乙"]], "right": [["對手甲"], [], ["對手丙"]]},
           "samples": seq(rows)}
    m = fake_match(end + timedelta(minutes=1))
    sv = SV.for_match(m, [rec])
    assert sv["隊友甲"]["alive"] == 30 and sv["隊友甲"]["total"] == 60
    assert sv["隊友甲"]["order"] == [1] and sv["我自己"]["order"] == [None]
    assert "對手乙" not in sv
    assert SV.for_match(fake_match(end + timedelta(hours=2)), [rec]) == {}
    other = dict(fake_match(end + timedelta(seconds=20)), record_no=6)      # 另一場時間更近：這筆紀錄不是這場的
    assert SV.for_match(m, [rec], [m, other]) == {}
    assert SV.for_match(m, [rec], [m]) != {}
    rows = {r["nick"]: r for r in RV.review_match(m, "我自己", [], store={}, survival_records=[rec])}
    a = rows["隊友甲"]["alive"]
    assert a["share"] == 0.5 and a["dpm_alive"] == 60000 / 2 / 0.5
    assert rows["對手乙"]["alive"] is None


def test_prune_shots(tmp_path):
    for d in ("20261201_1", "20261202_1", "20261203_1"):
        (tmp_path / d).mkdir()
    SV.prune_shots(str(tmp_path), 2)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["20261202_1", "20261203_1"]
