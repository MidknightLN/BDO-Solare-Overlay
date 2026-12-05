"""大數據回測的資料抓取：各職業（覺醒、繼承分開）排行前 N 名，每人最近 M 場。

- 名單：/ranking?class_type=X（API 只能依職業篩，分支在本機分；每職業最多看 MAX_RANKING_PAGES 頁）
- 場次：/players/{region}/{nick}?limit=50&page=…（每人 M 場＝M/50 次請求）
- 每組（職業＋分支）目標＝N × M 場「玩這個職業＋分支的積分場」：前 N 名抓完還不夠，就照排行往後抓，
  直到湊滿或名單用完
- 存在本機 cache/bulk_<伺服器>/（其他玩家的資料只在本機，不上傳）；可中斷後接續，額度用完隔天接著抓
- 更新（update()）：已抓過的玩家各重抓最新一頁（50 場）、依場次編號併進去，每人只保留最新 M 場；
  每人記下這次更新的標記（tag），中斷後接續時已更新的人跳過
- 跟進場查詢共用額度：每分鐘最多 BULK_PER_MIN 次（其餘留給進場查詢）；排隊／對戰中自動暫停；
  今日剩餘低於 BULK_DAILY_RESERVE 就停
"""
import json
import os
import re
import threading
import time
import urllib.parse

from solare import advisor as A

BULK_PER_MIN = 30
BULK_DAILY_RESERVE = 500
RANKING_PAGE = 100
MAX_RANKING_PAGES = 5          # 每職業最多翻幾頁排行（500 人）找分支
MAX_PLAYER_FACTOR = 3          # 場次不夠往後抓時，每組最多抓到 N × 3 人（冷門職業不會一直抓下去）


class Cancelled(Exception):
    pass


def bulk_dir():
    return os.path.join(A.CACHE_DIR, f"bulk_{A.REGION}")


def _safe(name):
    return re.sub(r'[\\/:*?"<>|]', "_", name)


def player_path(nick):
    return os.path.join(bulk_dir(), "players", _safe(nick) + ".json")


def load_plan():
    try:
        with open(os.path.join(bulk_dir(), "plan.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def class_codes():
    return sorted(A.CLASS_NAMES)


class Fetcher:
    """在背景執行緒跑 run()。progress(dict) 回報進度；paused() 為 True 時暫停（排隊／對戰中）。"""

    def __init__(self, per_group=10, per_player=200, max_requests=2500, progress=None, paused=None):
        self.per_group, self.per_player, self.max_requests = per_group, per_player, max_requests
        self.progress = progress or (lambda d: None)
        self.paused = paused or (lambda: False)
        self.cancel = threading.Event()
        self.requests = 0
        self._last = 0.0
        self.t0 = time.time()

    # ------------------------------------------------------------ 請求（限速、暫停、額度）
    def _get(self, path, params):
        if self.cancel.is_set():
            raise Cancelled()
        if self.requests >= self.max_requests:
            raise Cancelled("max")
        left = A._stats.get("daily_remaining")
        if left is not None and left < BULK_DAILY_RESERVE:
            raise Cancelled("quota")
        while self.paused():
            self._report(state="paused")
            if self.cancel.wait(2):
                raise Cancelled()
        wait = 60.0 / BULK_PER_MIN - (time.time() - self._last)
        if wait > 0 and self.cancel.wait(wait):
            raise Cancelled()
        self._last = time.time()
        self.requests += 1
        return A.api_get(path, params)

    def _report(self, **kw):
        self.progress({"requests": self.requests, "elapsed": time.time() - self.t0, **kw})

    # ------------------------------------------------------------ 名單
    def build_plan(self):
        """各職業的排行名單依分支分組（排行順序）→ plan.json。已有的職業不重抓。"""
        plan = load_plan() or {"groups": {}, "done_classes": []}
        codes = class_codes()
        for i, c in enumerate(codes):
            if c in plan["done_classes"]:
                continue
            self._report(state="plan", step=i + 1, steps=len(codes))
            found = {}
            for page in range(1, MAX_RANKING_PAGES + 1):
                d = self._get("/ranking", {"region": A.REGION, "class_type": c, "page": page, "limit": RANKING_PAGE})
                for p in d.get("players", []):
                    if p.get("class_type") != c or p.get("user_nickname") in (None, "Adventurer"):
                        continue
                    found.setdefault(str(p["skill_branch_type"]), []).append(
                        {"nick": p["user_nickname"], "rating": p.get("rank_rating")})
                if not d.get("pagination", {}).get("has_more"):
                    break
            for b, lst in found.items():
                plan["groups"][f"{c}:{b}"] = lst
            plan["done_classes"].append(c)
            A.write_json(os.path.join(bulk_dir(), "plan.json"), plan)
        return plan

    # ------------------------------------------------------------ 場次
    def fetch_player(self, nick):
        path = player_path(nick)
        if os.path.exists(path):
            return False
        out = []
        page = 1
        while len(out) < self.per_player:
            d = self._get(f"/players/{A.REGION}/{urllib.parse.quote(nick)}", {"limit": 50, "page": page})
            ms = d.get("matches", [])
            out += ms
            if not ms or not d.get("pagination", {}).get("has_more"):
                break
            page += 1
        A.write_json(path, {"nick": nick, "season": d.get("season"), "matches": out[:self.per_player]})
        return True

    def run(self):
        """回傳結束原因：done／cancel／max（達到本次請求上限）／quota（今日額度保留量）／error：訊息。"""
        try:
            os.makedirs(os.path.join(bulk_dir(), "players"), exist_ok=True)
            plan = self.build_plan()
            target = self.per_group * self.per_player
            groups = sorted(plan["groups"].items())
            for gi, (key, lst) in enumerate(groups):
                c, b = (int(x) for x in key.split(":"))
                have = 0
                for rank, p in enumerate(lst):
                    if rank >= self.per_group and have >= target:
                        break                         # 前 N 名抓完且場次已夠
                    if rank >= self.per_group * MAX_PLAYER_FACTOR:
                        break
                    if not os.path.exists(player_path(p["nick"])):
                        try:
                            self.fetch_player(p["nick"])
                        except A.AdvisorError as e:
                            if getattr(e, "code", None) != 404:
                                raise
                            # 改名或隱藏：記成空的，不再重抓
                            A.write_json(player_path(p["nick"]), {"nick": p["nick"], "matches": [], "error": 404})
                    have += len(group_matches(load_player(p["nick"]), p["nick"], c, b))
                    self._report(state="fetch", group=gi + 1, groups=len(groups), key=key, have=have, target=target)
            self._report(state="done", group=len(groups), groups=len(groups))
            return "done"
        except Cancelled as e:
            return str(e) or "cancel"
        except A.AdvisorError as e:
            return f"error：{e}"


def merge_matches(old, new, keep):
    """新抓的場次併進舊的（同場次編號以新的為準），新到舊排序，只留最新 keep 場。"""
    by = {m["record_no"]: m for m in old}
    by.update({m["record_no"]: m for m in new})
    return sorted(by.values(), key=lambda m: m["record_no"], reverse=True)[:keep]


def update_players(fetcher, tag):
    """已抓過的玩家各重抓最新一頁並合併（fetcher＝Fetcher，用它的限速與額度檢查）。
    回傳結束原因：done／cancel／max／quota／error：訊息。"""
    d = os.path.join(bulk_dir(), "players")
    try:
        files = sorted(os.listdir(d))
    except OSError:
        return "done"
    try:
        for i, name in enumerate(files):
            path = os.path.join(d, name)
            try:
                with open(path, encoding="utf-8") as f:
                    j = json.load(f)
            except (OSError, ValueError):
                continue
            if j.get("error") or j.get("updated") == tag:
                continue
            try:
                r = fetcher._get(f"/players/{A.REGION}/{urllib.parse.quote(j['nick'])}", {"limit": 50, "page": 1})
            except A.AdvisorError as e:
                if getattr(e, "code", None) != 404:
                    raise
                r = {"matches": []}                  # 改名或隱藏：保留舊資料
            j["matches"] = merge_matches(j.get("matches", []), r.get("matches", []), fetcher.per_player)
            j["season"] = r.get("season", j.get("season"))
            j["updated"] = tag
            A.write_json(path, j)
            fetcher._report(state="update", step=i + 1, steps=len(files))
        fetcher._report(state="done")
        return "done"
    except Cancelled as e:
        return str(e) or "cancel"
    except A.AdvisorError as e:
        return f"error：{e}"


def load_player(nick):
    try:
        with open(player_path(nick), encoding="utf-8") as f:
            return json.load(f).get("matches", [])
    except (OSError, ValueError):
        return []


def group_matches(ms, nick, cls, branch):
    """這位玩家用這個職業＋分支打的積分場（排除練習賽）。"""
    out = []
    for m in ms:
        if not m.get("vary_rank_rating"):
            continue
        me = next((p for p in m.get("allies", []) if p["user_nickname"] == nick), None)
        if me and me["class_type"] == cls and me["skill_branch_type"] == branch:
            out.append(m)
    return out


def load_players():
    """已抓到的玩家 {名字: 場次列表}。"""
    out = {}
    d = os.path.join(bulk_dir(), "players")
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for name in names:
        try:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                j = json.load(f)
            out[j["nick"]] = j.get("matches", [])
        except (OSError, ValueError, KeyError):
            continue
    return out
