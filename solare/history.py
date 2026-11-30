"""玩家場次本機快取：只抓新的場次，舊的存在 cache/history_<名字>.json 不重抓。

資料來自 /players 分頁（每頁 50 場，新到舊）。每次更新從第 1 頁開始抓，
碰到已存過的 record_no 就停 → 平常只要 1 次請求。換季（season 不同）會清掉重抓。
"""
import json
import math
import os

from solare import advisor as A

PAGE = 50


def _path(nick):
    safe = "".join(ch if ch.isalnum() else "_" for ch in nick)
    return os.path.join(A.CACHE_DIR, f"history_{safe}.json")


def load(nick):
    try:
        with open(_path(nick), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"nick": nick, "season": None, "rank_rating": None, "matches": {}}


def save(cache):
    os.makedirs(A.CACHE_DIR, exist_ok=True)
    with open(_path(cache["nick"]), "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)


def update(nick, want=600):
    """更新並回傳 (場次列表 新到舊, 目前分數)。want = 至少要有幾場（第一次抓多少頁）。
    已有快取時只抓到接上舊資料為止。"""
    cache = load(nick)
    old = set(cache["matches"])
    max_pages = math.ceil(want / PAGE)
    for page in range(1, max_pages + 1):
        d = A.api_get(f"/players/{A.REGION}/{A.urllib.parse.quote(nick)}", {"limit": PAGE, "page": page})
        if cache["season"] is not None and d.get("season") != cache["season"]:
            cache["matches"], old = {}, set()           # 換季：舊資料作廢
        cache["season"] = d.get("season")
        if page == 1:
            cache["rank_rating"] = d.get("rank_rating")
        ms = d.get("matches", [])
        for m in ms:
            cache["matches"][str(m["record_no"])] = m
        reached_old = any(str(m["record_no"]) in old for m in ms)
        enough = not old and len(cache["matches"]) >= want
        if reached_old or enough or not d.get("pagination", {}).get("has_more"):
            break
    save(cache)
    matches = sorted(cache["matches"].values(), key=lambda m: m["record_no"], reverse=True)
    return matches, cache["rank_rating"]


def cached(nick):
    """只讀本機快取、不連網 → (場次列表 新到舊, 快取時的分數)。"""
    cache = load(nick)
    matches = sorted(cache["matches"].values(), key=lambda m: m["record_no"], reverse=True)
    return matches, cache["rank_rating"]


def latest_record(nick):
    ms = load(nick)["matches"]
    return max(map(int, ms)) if ms else None


def to_participants(m):
    """/players 的場次格式 → /matches 的 participants 格式（給 advisor.raw_profile 用）。"""
    win = bool(m["is_winner"])
    ps = [dict(p, team=0, is_winner=win) for p in m.get("allies", [])]
    ps += [dict(p, team=1, is_winner=not win) for p in m.get("enemies", [])]
    return {"record_no": m["record_no"], "participants": ps}
