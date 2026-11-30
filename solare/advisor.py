"""
Solare Advisor — 索拉雷進場判斷工具
資料來源：Down Attack Public Solare API (https://down-attack.com/developers)
顯示結果時請註明資料來源 Down Attack。

用法：
  # 1) 建立個人檔案（抓最近 200 場，算出個人化的隊友職業相性、0 抓影響）
  python -m solare.advisor profile 你的角色名 --ref 參考玩家A --ref 參考玩家B

  # 只用 1350 分以上的場次、抓整季（目前分數抓不到時用 --current-rating 指定）
  python -m solare.advisor profile 你的角色名 --games 600 --min-rating 1350 --current-rating 1526

  # 2) 進場後判斷要不要打（隊友職業會用他最近一場自動判斷，也可以手動指定）
  python -m solare.advisor check 你的角色名 隊友A 隊友B
  python -m solare.advisor check 你的角色名 隊友A:26:1 隊友B:31:1   # 名稱:職業代碼:分支(1覺醒/2繼承)

環境變數：
  DA_API_KEY   你的 API key（不要寫死在程式裡）
"""
import json
import os
import sys
import time
import argparse
import statistics as st
import urllib.parse
import urllib.request
import urllib.error
import threading
from collections import defaultdict, deque

BASE = "https://down-attack.com/api/v1/public/solare"
USER_AGENT = "BDO-Solare-Overlay/0.1"
REGION = "TW"
# 快取放專案根目錄的 cache/（本模組在 solare/ 底下）
CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cache")


class AdvisorError(RuntimeError):
    """給 GUI 接的錯誤；CLI 會印出訊息後結束。"""

# ---------------------------------------------------------------- 職業資料
AWAKENING, SUCCESSION = 1, 2

CLASS_NAMES = {
    0: "戰士", 1: "哈薩辛", 2: "大賢者", 3: "悟空", 4: "遊俠", 5: "守護者", 6: "智者",
    7: "龍女", 8: "魔女", 9: "諾娃", 10: "珂賽爾", 11: "蘭", 12: "狂戰士", 15: "魅狐",
    16: "馴獸", 17: "莎亦", 19: "男拳", 20: "武士", 21: "梅花", 23: "女拳", 24: "女武神",
    25: "女忍者", 26: "忍者", 27: "黑騎", 28: "巫師", 29: "巡林", 30: "羽士",
    31: "女巫", 32: "女大劍", 33: "道士", 34: "神槍", 35: "探員",
}
# 17=莎亦：由 API 資料推斷（唯一未對應的代碼，2026-11-30），遊戲內遇到可再確認

# 只有一種型態的職業 → API 慣用的分支代碼（實測：探員是 2，其餘是 1）
SINGLE_FORM = {3: 1, 6: 1, 17: 1, 32: 1, 34: 1, 35: 2}

# 抓技招數：{職業代碼: (覺醒, 繼承)}。使用者提供的最終表（2026-11-30）。
# 只有一種型態的職業兩格填同一個值（不管 API 給哪個分支代碼都對）。
GRAB = {
    12: (3, 2),                                    # 狂戰士
    26: (2, 1), 5: (2, 1), 19: (2, 1),             # 忍者、守護者、男拳
    0: (1, 1), 9: (1, 1), 16: (1, 1), 23: (1, 1), 24: (1, 1), 25: (1, 1),  # 戰士、諾娃、馴獸、女拳、女武神、女忍者
    32: (1, 1), 3: (1, 1), 6: (1, 1),              # 女大劍、悟空、智者（單一型態）
    4: (1, 0), 10: (1, 0), 11: (1, 0), 1: (1, 0), 2: (1, 0), 7: (1, 0), 28: (1, 0),  # 遊俠、珂賽爾、蘭、哈薩辛、大賢者、龍女、巫師
    17: (0, 0), 34: (0, 0), 35: (0, 0),            # 莎亦、神槍、探員（單一型態）
    30: (0, 0), 31: (0, 0), 8: (0, 0), 20: (0, 0), 21: (0, 0),
    27: (0, 0), 15: (0, 0), 33: (0, 0), 29: (0, 0),  # 羽士、女巫、魔女、武士、梅花、黑騎、魅狐、道士、巡林
}


def has_grab(class_type, branch):
    return bool(grab_count(class_type, branch))


def grab_count(class_type, branch):
    """抓技招數；表裡沒有的職業視為 0。"""
    a, s = GRAB.get(class_type, (0, 0))
    return a if branch == AWAKENING else s


def class_label(class_type, branch):
    name = CLASS_NAMES.get(class_type, f"代碼{class_type}")
    if class_type in SINGLE_FORM:
        return name
    return f"{name}({'覺' if branch == AWAKENING else '繼'})"


# ---------------------------------------------------------------- 規則參數
RULES = {
    "rating_gap_hard": 200,     # 隊友比你低這麼多分 → 直接退
    "rating_gap_floor": 1400,   # 但只在隊友分數低於此值時才適用；高分段的人都會玩，差距影響小
    "zero_grab_hard": True,     # 我方 0 抓 → 直接退（前後半季驗證都成立）
    "recent_n": 20,             # 近期勝率看幾場
    "recent_low": 0.40,         # 近期勝率低於此 → -1
    "recent_min_games": 10,     # 近期場數不足就不判斷
    "class_good": 0.08,         # 調整後勝率差 ≥ +8% → 加分職業
    "class_bad": -0.08,         # 調整後勝率差 ≤ -8% → 扣分職業
    "shrink_k": 10,             # 個人資料要多少場才算可信（越大越保守）
    "class_min_games": 8,       # 自己＋參考玩家合計至少幾場，才拿職業相性來加減分
    "zero_grab_strong": -0.10,  # 0 抓影響 ≤ -10% → 扣 2 分
    "zero_grab_weak": -0.05,    # 0 抓影響 ≤ -5% → 扣 1 分
    "leave_at": -2,             # 總分 ≤ 此值 → 建議退出
}

# ---------------------------------------------------------------- API
# 限制：60 次/分鐘、5,000 次/天。用 60 秒滑動視窗計數（留緩衝），短時間內可連發、不必每次等 1 秒。
RATE_WINDOW = 60.0
RATE_MAX = 55            # 任意 60 秒內最多送出幾次（上限 60，留 5 次緩衝）
DAILY_RESERVE = 30       # 今日剩餘額度低於此值就停止查詢（保留給手動使用）

_sent = deque()          # 最近 60 秒內送出請求的時間
_deadline = None         # time.time() 的截止時間；None = 不限
_lock = threading.Lock() # 同時查多人（平行請求）時保護限速計數與統計
# 統計（每場結束由呼叫端 take_stats() 取走並歸零）
_stats = {"requests": 0, "throttled": 0, "minute_remaining": None, "daily_remaining": None}


def take_stats():
    """取出目前累計的查詢統計並把次數歸零（剩餘額度保留最後一次 API 回報的值）。"""
    with _lock:
        s = dict(_stats)
        _stats["requests"] = _stats["throttled"] = 0
    return s


def _wait_for_slot():
    """滑動視窗：60 秒內已送滿 RATE_MAX 次就等到最舊那次過期。"""
    now = time.time()
    while _sent and now - _sent[0] >= RATE_WINDOW:
        _sent.popleft()
    if len(_sent) >= RATE_MAX:
        wait = RATE_WINDOW - (now - _sent[0]) + 0.05
        _check_deadline(wait)
        time.sleep(wait)
        _wait_for_slot()


def _read_limits(headers):
    for key, name in (("minute_remaining", "X-RateLimit-Remaining"),
                      ("daily_remaining", "X-RateLimit-Daily-Remaining")):
        v = headers.get(name)
        if v is not None and str(v).isdigit():
            _stats[key] = int(v)


def set_deadline(seconds):
    """進場判斷用：超過 seconds 秒後所有 API 呼叫直接失敗（顯示「資料不足」）。None 取消。"""
    global _deadline
    _deadline = None if seconds is None else time.time() + seconds


def _check_deadline(extra_wait=0.0):
    if _deadline is not None and time.time() + extra_wait > _deadline:
        raise AdvisorError("超過時限，資料不足")


def _retry_after(e):
    # Retry-After 可能是秒數或 HTTP 日期；日期格式就保守等 5 秒
    try:
        return max(1, int(e.headers.get("Retry-After", "5")))
    except ValueError:
        return 5


def api_key():
    """API key：先看程式環境變數；沒有就讀 Windows 使用者環境變數（登錄檔 HKCU\\Environment）。
    setx 設定後，之前就開著的終端機讀不到新變數——從那裡啟動的程式也能用。"""
    key = os.environ.get("DA_API_KEY")
    if key:
        return key
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return winreg.QueryValueEx(k, "DA_API_KEY")[0] or None
    except OSError:
        return None


def api_get(path, params=None):
    """GET，60 秒滑動視窗限速，遇到 429 會依 Retry-After 重試；統計送出次數與剩餘額度。
    可多執行緒同時呼叫（同時查多位玩家）：限速計數與統計用 _lock 保護，網路請求本身不鎖。"""
    key = api_key()
    if not key:
        raise AdvisorError("找不到 API key：請設定環境變數 DA_API_KEY")
    if _stats["daily_remaining"] is not None and _stats["daily_remaining"] < DAILY_RESERVE:
        raise AdvisorError(f"今日查詢額度剩 {_stats['daily_remaining']} 次，暫停查詢")
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    for attempt in range(5):
        with _lock:
            _wait_for_slot()
            _check_deadline()
            _sent.append(time.time())
            _stats["requests"] += 1
        # Cloudflare 會擋 Python 預設 User-Agent（Error 1010），改送通用的程式名稱
        req = urllib.request.Request(url, headers={"X-API-Key": key, "Accept": "application/json",
                                                   "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                with _lock:
                    _read_limits(r.headers)
                return json.load(r)
        except urllib.error.HTTPError as e:
            with _lock:
                _read_limits(e.headers)
            if e.code == 429:
                with _lock:
                    _stats["throttled"] += 1
                ra = _retry_after(e)
                _check_deadline(ra)
                time.sleep(ra)
                continue
            err = AdvisorError(f"HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
            err.code = e.code
            raise err
        except urllib.error.URLError as e:
            raise AdvisorError(f"連線失敗：{e.reason}")
    raise AdvisorError("重試太多次仍失敗")


def fetch_matches(nick, total=200):
    """抓某玩家最近 total 場（每頁 50，用 before_record_no 往前翻）。"""
    out, before = [], None
    while len(out) < total:
        params = {"region": REGION, "nick": nick, "limit": min(50, total - len(out))}
        if before:
            params["before_record_no"] = before
        d = api_get("/matches", params)
        ms = d.get("matches", [])
        if not ms:
            break
        out += ms
        before = d.get("next_before_record_no")
        if not before:
            break
    # 去重、只留有這位玩家的場次
    seen = {}
    for m in out:
        if any(p["user_nickname"] == nick for p in m["participants"]):
            seen[m["record_no"]] = m
    return sorted(seen.values(), key=lambda m: m["record_no"], reverse=True)


def fetch_player(nick, limit=20):
    """玩家頁（一次請求）：目前分數 rank_rating、各職業整季戰績 classes、近 limit 場 matches
    （每場的 allies 含本人，有職業／分支／勝負）。查無此人（404）回傳 None。"""
    try:
        return api_get(f"/players/{REGION}/{urllib.parse.quote(nick)}", {"limit": limit})
    except AdvisorError as e:
        if getattr(e, "code", None) == 404:
            return None
        raise


def fetch_rating(nick):
    """從玩家頁面取目前分數。回傳格式未驗證，找不到時印出欄位方便調整。"""
    d = api_get(f"/players/{REGION}/{urllib.parse.quote(nick)}", {"limit": 1})
    for path in (("rating",), ("rank_rating",), ("score",), ("points",),
                 ("player", "rating"), ("profile", "rating"), ("ranked", "rating")):
        x = d
        for k in path:
            x = x.get(k) if isinstance(x, dict) else None
        if isinstance(x, (int, float)):
            return x
    # 不 print（GUI 看不到）；欄位清單記下來，供 debug 指令或 UI 顯示
    fetch_rating.last_keys = list(d.keys()) if isinstance(d, dict) else []
    return None


fetch_rating.last_keys = []


# ---------------------------------------------------------------- 分析
def _me(m, nick):
    return next(p for p in m["participants"] if p["user_nickname"] == nick)


def raw_profile(matches, nick):
    """單一玩家：平時勝率、各隊友職業的勝率差、0 抓的勝率差。"""
    rows = []
    for m in matches:
        me = _me(m, nick)
        mates = [p for p in m["participants"] if p["team"] == me["team"] and p is not me]
        team_grabs = sum(has_grab(p["class_type"], p["skill_branch_type"])
                         for p in [me] + mates)
        rows.append((int(me["is_winner"]), mates, team_grabs))
    if not rows:
        return None
    base = st.mean(w for w, _, _ in rows)
    cls = defaultdict(list)
    for w, mates, _ in rows:
        for p in mates:
            cls[(p["class_type"], p["skill_branch_type"])].append(w - base)
    zero = [w - base for w, _, g in rows if g == 0]
    me0 = _me(matches[0], nick)
    return {
        "nick": nick,
        "my_class": [me0["class_type"], me0["skill_branch_type"]],
        "games": len(rows),
        "base_wr": base,
        "class": {f"{c}:{b}": [st.mean(v), len(v)] for (c, b), v in cls.items()},
        "zero_grab": [st.mean(zero) if zero else 0.0, len(zero)],
    }


def shrink(own, n_own, prior, k):
    return (own * n_own + prior * k) / (n_own + k)


def filter_by_rating(matches, nick, current_rating, min_rating):
    """用目前分數往回推算每場當時的分數，只留 >= min_rating 的場次。
    matches 需為新到舊排序。越早的場次推算誤差越大（定位賽等）。"""
    if min_rating is None or current_rating is None:
        return matches
    kept, r = [], current_rating
    for m in matches:  # 新 -> 舊
        delta = _me(m, nick).get("vary_rank_rating") or 0
        before = r - delta          # 這場開打前的分數
        if before >= min_rating:
            kept.append(m)
        r = before
    return kept


def build_profile(nick, refs=(), total=200, min_rating=None, current_rating=None, offline=()):
    """個人檔案；refs = 同職業參考玩家，用來當樣本少時的先驗。
    min_rating：只用開打前分數 >= 此值的場次（需要目前分數，可用 current_rating 指定）。
    offline：這些玩家只用本機快取、不連網（每場結束後自動重算時用，省請求）。"""
    from solare import history   # 延遲載入（history 也 import 本模組）
    warnings = []
    ratings = {}

    def load(n, cur=None):
        # 用本機快取：只抓新場次，舊的不重查（第一次才抓滿 total 場）
        raw, api_rating = history.cached(n) if n in offline else history.update(n, total)
        ratings[n] = api_rating
        ms = [history.to_participants(m) for m in raw[:total]]
        if min_rating is not None:
            if cur is None:
                cur = api_rating
            if cur is None:
                warnings.append(f"拿不到 {n} 的目前分數，{n} 的場次不做分數篩選")
            ms = filter_by_rating(ms, n, cur, min_rating)
        return ms

    me = raw_profile(load(nick, current_rating), nick)
    if me is None:
        raise AdvisorError("篩選後沒有任何場次，請降低 --min-rating")
    ref_profiles = []
    for r in refs:
        rp = raw_profile(load(r), r)
        if rp:
            ref_profiles.append(rp)
    k = RULES["shrink_k"]

    # 先驗：參考玩家依場數加權平均
    prior_cls = defaultdict(lambda: [0.0, 0])
    prior_zero = [0.0, 0]
    for rp in ref_profiles:
        for key, (v, n) in rp["class"].items():
            prior_cls[key][0] += v * n
            prior_cls[key][1] += n
        prior_zero[0] += rp["zero_grab"][0] * rp["zero_grab"][1]
        prior_zero[1] += rp["zero_grab"][1]

    adj = {}
    for key in set(me["class"]) | set(prior_cls):
        own, n = me["class"].get(key, [0.0, 0])
        ps, pn = prior_cls.get(key, [0.0, 0])
        prior = ps / (pn + k)  # 參考玩家的資料也往 0 收斂，避免幾場就下結論
        adj[key] = [shrink(own, n, prior, k), n, pn]
    pz = prior_zero[0] / (prior_zero[1] + k)
    me["class_adj"] = adj
    me["zero_grab_adj"] = shrink(me["zero_grab"][0], me["zero_grab"][1], pz, k)
    me["refs"] = [rp["nick"] for rp in ref_profiles]
    me["warnings"] = warnings
    me["built_at"] = time.time()
    # 記下建立參數，每場結束後自動重算時沿用
    me["params"] = {"refs": list(refs), "total": total, "min_rating": min_rating}
    # 進場時就不必再打一次 API 查自己的分數（4 次請求內完成）
    me["rating"] = current_rating if current_rating is not None else ratings.get(nick)
    return me


def save_profile(p):
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(os.path.join(CACHE_DIR, f"profile_{p['nick']}.json"), "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False, indent=1)


def load_profile(nick):
    path = os.path.join(CACHE_DIR, f"profile_{nick}.json")
    if not os.path.exists(path):
        raise AdvisorError(f"找不到 {nick} 的個人檔案，請先執行：python -m solare.advisor profile {nick}")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- 判斷
def teammate_info(arg):
    """'名稱' 或 '名稱:職業代碼:分支'。回傳名稱、職業、分支、近期勝率、場數。"""
    parts = arg.split(":")
    nick = parts[0]
    t = teammate_from_matches(nick, fetch_matches(nick, RULES["recent_n"]))
    if len(parts) == 3:
        t["class"], t["branch"] = int(parts[1]), int(parts[2])
    return t


def teammate_from_matches(nick, recent):
    """由已抓好的近期場次整理隊友資料；職業用他最近一場。"""
    if recent:
        p = _me(recent[0], nick)
        c, b = p["class_type"], p["skill_branch_type"]
    else:
        c, b = None, None
    wr = st.mean(int(_me(m, nick)["is_winner"]) for m in recent) if recent else None
    return {"nick": nick, "class": c, "branch": b, "recent_wr": wr, "recent_n": len(recent)}


def decide(profile, my_rating, mates, mate_ratings):
    R, score, log = RULES, 0, []

    for t, r in zip(mates, mate_ratings):
        if (my_rating is not None and r is not None
                and r < R["rating_gap_floor"]
                and my_rating - r >= R["rating_gap_hard"]):
            return "退出", [f"{t['nick']} 分數 {r}（低於 {R['rating_gap_floor']}）且比你低 {my_rating - r:.0f}"]
    # 分數抓不到時分差規則等於沒檢查，要讓使用者知道
    if my_rating is None:
        log.append("你的分數未知：分差規則未檢查")
    for t, r in zip(mates, mate_ratings):
        if r is None:
            log.append(f"{t['nick']} 分數未知：分差規則未檢查")

    mc, mb = profile["my_class"]
    grabs = has_grab(mc, mb) + sum(has_grab(t["class"], t["branch"]) for t in mates if t["class"] is not None)
    unknown = any(t["class"] is None for t in mates)
    if grabs == 0 and unknown:
        # 規格：隊友職業抓不到時不套用 0 抓規則（原版會走到下方軟性扣分，可能誤判成退出）
        log.append("隊友職業未知：0 抓規則未檢查")
    elif grabs == 0 and R["zero_grab_hard"]:
        return "退出", ["我方 0 抓（固定規則）"]
    elif grabs == 0:
        z = profile["zero_grab_adj"]
        pts = -2 if z <= R["zero_grab_strong"] else -1 if z <= R["zero_grab_weak"] else 0
        score += pts
        log.append(f"我方 0 抓（你的 0 抓影響 {z:+.0%}）→ {pts:+d}")

    for t in mates:
        if t["class"] is not None:
            adj = profile["class_adj"].get(f"{t['class']}:{t['branch']}")
            if adj and adj[1] + adj[2] >= R["class_min_games"]:
                v = adj[0]
                pts = 1 if v >= R["class_good"] else -1 if v <= R["class_bad"] else 0
                if pts:
                    score += pts
                    log.append(f"{t['nick']} {class_label(t['class'], t['branch'])} 相性 {v:+.0%} → {pts:+d}")
        if t["recent_wr"] is not None and t["recent_n"] >= R["recent_min_games"] and t["recent_wr"] < R["recent_low"]:
            score -= 1
            log.append(f"{t['nick']} 近 {t['recent_n']} 場勝率 {t['recent_wr']:.0%} → -1")

    log.append(f"總分 {score}（≤ {R['leave_at']} 退出）")
    return ("退出" if score <= R["leave_at"] else "打"), log


# ---------------------------------------------------------------- CLI
def print_classes(p, show_all=False):
    """個人檔案的隊友職業相性總表：調整後勝率差、自己／參考玩家場數、是否計分。"""
    import datetime
    built = datetime.datetime.fromtimestamp(p["built_at"]).strftime("%Y-%m-%d %H:%M") if p.get("built_at") else "?"
    params = p.get("params", {})
    print(f"{p['nick']} 的隊友職業相性（建立於 {built}；{p['games']} 場"
          + (f"、賽前分數 ≥ {params['min_rating']}" if params.get("min_rating") else "")
          + f"；參考玩家 {', '.join(p.get('refs', [])) or '無'}）")
    print(f"平時勝率 {p['base_wr']:.1%}　我方 0 抓影響 {p['zero_grab_adj']:+.1%}")
    print(f"判定：自己＋參考合計 ≥ {RULES['class_min_games']} 場才計分；"
          f"≥ {RULES['class_good']:+.0%} 加 1 分、≤ {RULES['class_bad']:+.0%} 扣 1 分")
    import unicodedata

    def ljust(s, width):   # 中文字佔兩格，對齊用
        w = sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in s)
        return s + " " * max(0, width - w)

    print(f"{ljust('隊友職業', 12)}{'相性':>8}  {'自己':>4}  {'參考':>4}  判定")
    rows = sorted(p["class_adj"].items(), key=lambda kv: -kv[1][0])
    for key, (v, n, pn) in rows:
        enough = n + pn >= RULES["class_min_games"]
        if not enough and not show_all:
            continue
        mark = ("加分 +1" if v >= RULES["class_good"] else "扣分 -1" if v <= RULES["class_bad"] else "—") \
            if enough else "樣本不足"
        label = class_label(*map(int, key.split(":")))
        print(f"{ljust(label, 12)}{v:>+9.1%}  {n:>6}  {pn:>6}  {mark}")


def main():
    ap = argparse.ArgumentParser(description="索拉雷進場判斷（資料來源：Down Attack）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("profile")
    p1.add_argument("nick")
    p1.add_argument("--ref", action="append", default=[], help="同職業參考玩家，可多個")
    p1.add_argument("--games", type=int, default=200, help="最多抓幾場，整季可設 600")
    p1.add_argument("--min-rating", type=int, default=None, help="只用開打前分數 >= 此值的場次，例如 1350")
    p1.add_argument("--current-rating", type=int, default=None, help="你目前的分數（抓不到時手動指定）")
    p2 = sub.add_parser("check")
    p2.add_argument("nick")
    p2.add_argument("mates", nargs=2)
    p3 = sub.add_parser("classes", help="列出個人檔案裡所有隊友職業的相性（不連網）")
    p3.add_argument("nick")
    p3.add_argument("--all", action="store_true", help="連樣本不足的也列出")
    a = ap.parse_args()

    if a.cmd == "classes":
        print_classes(load_profile(a.nick), a.all)
        print("資料來源：Down Attack")
        return

    if a.cmd == "profile":
        p = build_profile(a.nick, a.ref, a.games, a.min_rating, a.current_rating)
        save_profile(p)
        print(f"{p['nick']}：{p['games']} 場，平時勝率 {p['base_wr']:.1%}，參考玩家 {p['refs']}")
        print(f"0 抓影響（調整後）：{p['zero_grab_adj']:+.1%}")
        if p["rating"] is None:
            print(f"[注意] 抓不到你的目前分數：/players 回傳的欄位有 {fetch_rating.last_keys}，"
                  "請修改 fetch_rating() 或用 --current-rating 指定")
        else:
            print(f"目前分數：{p['rating']}")
        for w in p["warnings"]:
            print("[注意]", w)
        ok = {k: v for k, v in p["class_adj"].items() if v[1] + v[2] >= RULES["class_min_games"]}
        good = sorted(((v[0], k) for k, v in ok.items() if v[0] >= RULES["class_good"]), reverse=True)
        bad = sorted((v[0], k) for k, v in ok.items() if v[0] <= RULES["class_bad"])
        lab = lambda k: class_label(*map(int, k.split(":")))
        print("加分隊友：", "、".join(f"{lab(k)} {v:+.0%}" for v, k in good) or "無")
        print("扣分隊友：", "、".join(f"{lab(k)} {v:+.0%}" for v, k in bad) or "無")
    else:
        prof = load_profile(a.nick)
        mates = [teammate_info(x) for x in a.mates]
        my_r = prof.get("rating")
        mate_r = [fetch_rating(t["nick"]) for t in mates]
        verdict, log = decide(prof, my_r, mates, mate_r)
        print(f"建議：{verdict}")
        for line in log:
            print(" -", line)
    s = take_stats()
    print(f"本次查詢 {s['requests']} 次（限速重試 {s['throttled']} 次）"
          + (f"，今日剩 {s['daily_remaining']} 次" if s["daily_remaining"] is not None else ""))
    print("資料來源：Down Attack")


if __name__ == "__main__":
    # 用 python -m solare.advisor 執行時本檔是 __main__，history 會另外 import 一份 solare.advisor，
    # 兩份的查詢統計、限速計數會分開。統一改呼叫 import 進來的那份。
    from solare import advisor as _mod
    try:
        _mod.main()
    except _mod.AdvisorError as e:
        sys.exit(str(e))
