"""複盤：每場每個人的表現 vs 他自己同職業「平常」的數字（不花額外 API）。

平常的數字從哪來：
  - 隊友、對手：overlay 查他時（進場查隊友、開打後查對手）一次抓近 FETCH_N 場，
    依職業＋分支算平均，存成快照 cache/norms_<伺服器>.json（只在本機，不上傳）
  - 自己：本機場次快取，那場之前同職業的近 FETCH_N 場
快照記下「當時他最新一場的編號」，複盤某場時只用那場之前抓的快照（不會把那場自己算進平常）。
"""
import json
import os
import statistics as st
import threading

from solare import advisor as A

FETCH_N = 50            # 查一個人時抓幾場（近期勝率、練角只用前 RULES["recent_n"] 場）
MIN_GAMES = 5           # 同職業少於幾場不算平常
KEEP_SNAPSHOTS = 3      # 每人保留幾份快照
LOW, HIGH = -0.20, 0.20   # 傷害/分比平常低（高）這麼多 → 標「偏低」（「偏高」）
MORE_DEATHS = 1.5         # 死亡比平常多這麼多次 → 標「偏低」

_lock = threading.Lock()    # 查隊友、對手是平行的：寫快照要排隊


def _path():
    return os.path.join(A.CACHE_DIR, f"norms_{A.REGION}.json")


def player_stats(m, nick):
    """這場這個人的數字；不在場或缺時長回傳 None。"""
    t = (m.get("play_time_seconds") or 0) / 60
    team = next((side for side in (m.get("allies", []), m.get("enemies", []))
                 if any(p["user_nickname"] == nick for p in side)), None)
    if not t or team is None:
        return None
    p = next(p for p in team if p["user_nickname"] == nick)
    total = sum(q["damage_done"] for q in team) or 1
    return {"cls": (p["class_type"], p["skill_branch_type"]), "dpm": p["damage_done"] / t,
            "k": p["kill_count"], "d": p["death_count"], "cc": p["cc_applied_count"],
            "share": p["damage_done"] / total}


def norms_from_matches(nick, matches):
    """{"職業:分支": {"n", "dpm", "k", "d", "cc", "share"}}：他自己用這個職業打的積分賽平均。
    場數少於 MIN_GAMES 的職業也記下（只當「數據不足」顯示，不拿來比）。"""
    by = {}
    for m in matches:
        if not m.get("vary_rank_rating"):
            continue
        s = player_stats(m, nick)
        if s:
            by.setdefault(s["cls"], []).append(s)
    return {f"{c}:{b}": {"n": len(v), **{k: round(st.mean(x[k] for x in v), 3) for k in ("dpm", "k", "d", "cc", "share")}}
            for (c, b), v in by.items()}


def load():
    try:
        with open(_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def remember(nick, matches):
    """查到一個人的近期場次 → 存一份平常數字的快照（同一份資料不重複存）。"""
    if not matches:
        return
    norms = norms_from_matches(nick, matches)
    if not norms:
        return
    latest = max(m["record_no"] for m in matches)
    with _lock:
        d = load()
        snaps = [s for s in d.get(nick, []) if s["latest"] != latest]
        d[nick] = (snaps + [{"latest": latest, "norms": norms}])[-KEEP_SNAPSHOTS:]
        A.write_json(_path(), d)


def norm_for(store, nick, cls, record_no):
    """record_no 那場之前抓的最新快照裡，這個職業的平常數字；沒有回傳 None。"""
    snaps = [s for s in store.get(nick, []) if s["latest"] < record_no]
    if not snaps:
        return None
    return max(snaps, key=lambda s: s["latest"])["norms"].get(f"{cls[0]}:{cls[1]}")


def my_norm(my_matches, nick, cls, record_no):
    """自己：那場之前同職業的近 FETCH_N 場（本機場次快取）。"""
    before = sorted((m for m in my_matches if m["record_no"] < record_no), key=lambda m: m["record_no"], reverse=True)
    same = [m for m in before if (player_stats(m, nick) or {}).get("cls") == cls][:FETCH_N]
    return norms_from_matches(nick, same).get(f"{cls[0]}:{cls[1]}")


def enough(n):
    """平常數字夠不夠拿來比（同職業至少 MIN_GAMES 場）。"""
    return bool(n) and n["n"] >= MIN_GAMES


def judge(s, n):
    """這場 vs 平常：(傷害/分差的比例, 死亡差, 標記 "low"/"high"/None)。"""
    rel = s["dpm"] / n["dpm"] - 1 if n["dpm"] else 0.0
    dd = s["d"] - n["d"]
    flag = "low" if rel <= LOW or dd >= MORE_DEATHS else "high" if rel >= HIGH else None
    return rel, dd, flag


def review_match(m, my_nick, my_matches, store=None):
    """一場的複盤：[{"side": "me"/"mate"/"enemy", "nick", "stats", "norm", "rel", "dd", "flag"}]（我方在前）。
    norm：None＝沒查過這個人；norm["n"] < MIN_GAMES＝他這個職業場數太少（數據不足），rel／flag 為 None。"""
    store = load() if store is None else store
    rows = []
    for side, team in (("mate", m.get("allies", [])), ("enemy", m.get("enemies", []))):
        for p in team:
            nick = p["user_nickname"]
            s = player_stats(m, nick)
            if s is None:
                continue
            me = nick == my_nick
            n = my_norm(my_matches, nick, s["cls"], m["record_no"]) if me else norm_for(store, nick, s["cls"], m["record_no"])
            rel, dd, flag = judge(s, n) if enough(n) else (None, None, None)
            rows.append({"side": "me" if me else side, "nick": nick, "stats": s, "norm": n,
                         "rel": rel, "dd": dd, "flag": flag})
    rows.sort(key=lambda r: ("me", "mate", "enemy").index(r["side"]))
    return rows


def summary(matches, my_nick, my_matches, store=None):
    """多場合計：你、隊友（每人）各自比平常的傷害/分與死亡、偏低的次數。"""
    store = load() if store is None else store
    acc = {"me": [], "mate": []}
    for m in matches:
        for r in review_match(m, my_nick, my_matches, store):
            if r["side"] in acc and enough(r["norm"]):
                acc[r["side"]].append(r)
    out = {}
    for k, v in acc.items():
        out[k] = {"n": len(v), "rel": st.mean(r["rel"] for r in v) if v else None,
                  "dd": st.mean(r["dd"] for r in v) if v else None, "low": sum(r["flag"] == "low" for r in v)}
    return out
