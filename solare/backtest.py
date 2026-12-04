"""大數據回測：各職業（覺醒、繼承分開）前段玩家的紀錄 → 哪些規則對這個職業「通用」。

每位玩家只用他玩這個職業＋分支的積分場（bulk.group_matches），規則與個人分析相同（analysis.RULE_TESTS）。
判定通用（規格第 11 節）：
  - 合計勝率差 ≤ UNIVERSAL_DIFF（-5%）
  - 合計觸發 ≥ UNIVERSAL_MIN_GAMES（30）場
  - 有觸發的玩家中 ≥ 70% 方向一致（勝率差 < 0），且至少 3 人
  - 每位玩家的場次依時間切成前後兩半，前、後半合計都 ≤ -5%
另列各組的有利／不利隊友職業、對手職業（合計 ≥ 30 場）。
報告只有統計數字，不含玩家名字。
"""
import csv
import os
from collections import defaultdict

from solare import advisor as A
from solare import analysis as AN
from solare import bulk as B

UNIVERSAL_DIFF = -0.05
UNIVERSAL_MIN_GAMES = 30
UNIVERSAL_AGREE = 0.70
UNIVERSAL_MIN_PLAYERS = 3
CLASS_MIN_GAMES = 30


def _pool(per_player):
    """[(nick, 場次)] → 每條規則的合計 {key: {n, w, games, wins}}，與各玩家的勝率差。"""
    out = {key: {"n": 0, "w": 0, "games": 0, "wins": 0, "dirs": []} for key, _, _ in AN.RULE_TESTS}
    for nick, ms in per_player:
        for r in AN.rule_effects(ms, nick):
            s = out[r["key"]]
            s["n"] += r["n"]
            s["w"] += r["w"]
            s["games"] += len(ms)
            s["wins"] += round(r["base"] * len(ms))
            if r["n"]:
                s["dirs"].append(r["diff"])
    for s in out.values():
        base = s["wins"] / s["games"] if s["games"] else 0
        s["base"] = base
        s["wr"] = s["w"] / s["n"] if s["n"] else None
        s["diff"] = (s["wr"] - base) if s["n"] else 0.0
    return out


def _halves(ms):
    ms = sorted(ms, key=lambda m: m["record_no"])
    h = len(ms) // 2
    return ms[:h], ms[h:]


def _class_pool(per_player, side, min_games=CLASS_MIN_GAMES):
    """合計各職業同場時的勝率差（對每位玩家的平時勝率）。"""
    stat = defaultdict(lambda: [0, 0.0, 0])          # 場數、勝場 − 平時期望、勝場
    for nick, ms in per_player:
        for r in AN.class_table(ms, nick, side, k=0, use_matrix=False):
            s = stat[(r["cls"], r["branch"])]
            s[0] += r["n"]
            s[1] += r["n"] * r["diff"]
            s[2] += r["w"]
    rows = [{"cls": c, "branch": b, "n": n, "wr": w / n, "diff": d / n}
            for (c, b), (n, d, w) in stat.items() if n >= min_games]
    rows.sort(key=lambda r: r["diff"], reverse=True)
    return rows


def analyze(plan=None, players=None):
    """回傳每組的結果 [{"key", "cls", "branch", "players", "games", "rules": {key: {...}}, "mates", "enemies"}]。"""
    plan = plan or B.load_plan() or {"groups": {}}
    players = players if players is not None else B.load_players()
    out = []
    for key, lst in sorted(plan["groups"].items()):
        c, b = (int(x) for x in key.split(":"))
        per_player = []
        for p in lst:
            ms = B.group_matches(players.get(p["nick"], []), p["nick"], c, b)
            if ms:
                per_player.append((p["nick"], ms))
        if not per_player:
            continue
        pooled = _pool(per_player)
        first = _pool([(n, _halves(ms)[0]) for n, ms in per_player])
        second = _pool([(n, _halves(ms)[1]) for n, ms in per_player])
        rules = {}
        for rk, when, _ in AN.RULE_TESTS:
            s = pooled[rk]
            dirs = s["dirs"]
            agree = sum(1 for d in dirs if d < 0) / len(dirs) if dirs else 0
            universal = (s["n"] >= UNIVERSAL_MIN_GAMES and s["diff"] <= UNIVERSAL_DIFF
                         and len(dirs) >= UNIVERSAL_MIN_PLAYERS and agree >= UNIVERSAL_AGREE
                         and first[rk]["diff"] <= UNIVERSAL_DIFF and second[rk]["diff"] <= UNIVERSAL_DIFF)
            rules[rk] = {"when": when, "n": s["n"], "wr": s["wr"], "base": s["base"], "diff": s["diff"],
                         "players": len(dirs), "agree": agree, "first": first[rk]["diff"],
                         "second": second[rk]["diff"], "universal": universal}
        out.append({"key": key, "cls": c, "branch": b, "players": len(per_player),
                    "games": sum(len(ms) for _, ms in per_player), "rules": rules,
                    "mates": _class_pool(per_player, "allies"), "enemies": _class_pool(per_player, "enemies"),
                    "mates_all": _class_pool(per_player, "allies", 1),
                    "enemies_all": _class_pool(per_player, "enemies", 1)})
    return out


def write_reports(results, folder=None):
    """report.md（可讀）與 report.csv（每組每條規則一列）→ 回傳兩個路徑。"""
    folder = folder or B.bulk_dir()
    os.makedirs(folder, exist_ok=True)
    md, cs = os.path.join(folder, "report.md"), os.path.join(folder, "report.csv")
    keys = [k for k, _, _ in AN.RULE_TESTS]
    lines = ["# 大數據回測（各職業排行前段玩家）", "",
             f"判定通用：勝率差 ≤ {UNIVERSAL_DIFF:.0%}、觸發 ≥ {UNIVERSAL_MIN_GAMES} 場、"
             f"≥ {UNIVERSAL_AGREE:.0%} 玩家方向一致（至少 {UNIVERSAL_MIN_PLAYERS} 人）、前後半都成立。資料來源：Down Attack", "",
             "| 職業 | 人數 | 場數 | " + " | ".join(keys) + " |",
             "|---|---|---|" + "---|" * len(keys)]
    for g in results:
        cells = []
        for k in keys:
            r = g["rules"][k]
            cells.append("-" if not r["n"] else f"{r['diff']:+.0%}（{r['n']}）" + (" ✅" if r["universal"] else ""))
        lines.append(f"| {A.class_label(g['cls'], g['branch'])} | {g['players']} | {g['games']} | " + " | ".join(cells) + " |")
    lines += ["", "## 有利／不利隊友與對手職業（合計 ≥ 30 場）", ""]
    for g in results:
        def fmt(rows):
            return "、".join(f"{A.class_label(r['cls'], r['branch'])} {r['diff']:+.0%}" for r in rows) or "-"
        lines.append(f"- **{A.class_label(g['cls'], g['branch'])}**：隊友有利 {fmt(g['mates'][:3])}；"
                     f"隊友不利 {fmt(g['mates'][::-1][:3])}；對手好打 {fmt(g['enemies'][:3])}；對手難打 {fmt(g['enemies'][::-1][:3])}")
    with open(md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(cs, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["class", "branch", "class_name", "players", "games", "rule", "when", "triggered", "win_rate",
                    "base", "diff", "players_triggered", "agree", "first_half", "second_half", "universal"])
        for g in results:
            for k in keys:
                r = g["rules"][k]
                w.writerow([g["cls"], g["branch"], A.class_label(g["cls"], g["branch"]), g["players"], g["games"], k,
                            r["when"], r["n"], "" if r["wr"] is None else round(r["wr"], 4), round(r["base"], 4),
                            round(r["diff"], 4), r["players"], round(r["agree"], 3), round(r["first"], 4),
                            round(r["second"], 4), r["universal"]])
    return md, cs


def alt_class_effect(players, window=20, max_n=2):
    """練角：這場的職業在他前 window 場（積分賽）中出現 ≤ max_n 次時的勝率，和本人平時比。
    players＝{名字: 場次}；回傳 {"n", "wr", "diff"}（diff＝觸發場勝負減本人平時勝率的平均），沒有觸發回傳 None。"""
    n = w = 0
    d = 0.0
    for nick, ms in players.items():
        rows = []
        for m in sorted(ms, key=lambda m: m["record_no"]):
            me = next((p for p in m.get("allies", []) if p["user_nickname"] == nick), None)
            if me and m.get("vary_rank_rating"):
                rows.append((me["class_type"], bool(m["is_winner"])))
        if len(rows) <= window:
            continue
        base = sum(x for _, x in rows) / len(rows)
        for i in range(window, len(rows)):
            c, x = rows[i]
            if sum(1 for p, _ in rows[i - window:i] if p == c) <= max_n:
                n, w, d = n + 1, w + x, d + x - base
    return {"n": n, "wr": round(w / n, 4), "diff": round(d / n, 4)} if n else None


def class_matrix(results, season=None, players=None):
    """職業對職業相性表（附在程式裡發佈）：
    {"mates": {"自己職業:分支": {"隊友職業:分支": [勝率差, 場數]}}, "enemies": {...}}
    勝率差＝同場時的勝率 − 那位玩家平時的勝率（各組前段玩家合計）。不含玩家名字。"""
    import time
    out = {"region": A.REGION, "season": season, "built": time.strftime("%Y-%m-%d"),
           "source": "Down Attack", "mates": {}, "enemies": {}}
    for g in results:
        for side in ("mates", "enemies"):
            out[side][g["key"]] = {f"{r['cls']}:{r['branch']}": [round(r["diff"], 4), r["n"]]
                                   for r in g[side + "_all"]}
    if players:
        out["rules"] = alt_rules(players)
    return out


def alt_rules(players):
    """相性表的 "rules"：練角在各門檻的效果（alt_class_by_max），alt_class＝預設門檻 2。"""
    by_max = {str(k): alt_class_effect(players, max_n=k) for k in A.ALT_MAX_RANGE}
    return {"alt_class": by_max["2"], "alt_class_by_max": {k: v for k, v in by_max.items() if v}}
