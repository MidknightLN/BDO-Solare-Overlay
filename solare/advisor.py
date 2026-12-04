"""
Solare Advisor — 索拉雷進場判斷工具
資料來源：Down Attack Public Solare API (https://down-attack.com/developers)
顯示結果時請註明資料來源 Down Attack。

用法：
  # 1) 建立個人檔案（抓最近 200 場，算出個人化的隊友職業相性、0 抓影響）
  python -m solare.advisor profile 你的家門名稱 --ref 參考玩家A --ref 參考玩家B

  # 抓整季（目前分數抓不到時用 --current-rating 指定；--min-rating 可只用某分數以上的場次）
  python -m solare.advisor profile 你的家門名稱 --games 600 --current-rating 1526

  # 2) 進場後判斷要不要打（隊友職業會用他最近一場自動判斷，也可以手動指定）
  python -m solare.advisor check 你的家門名稱 隊友A 隊友B
  python -m solare.advisor check 你的家門名稱 隊友A:26:1 隊友B:31:1   # 名稱:職業代碼:分支(1覺醒/2繼承)

API key：config.json 的 api_key（主視窗「設定」頁填入；不要寫死在程式裡）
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
# Down Attack 支援的伺服器（2026-12-01 由 API 錯誤訊息確認）；目前用哪個由 set_region() 設定
REGIONS = ("TW", "NA", "EU", "KR", "JP", "SA", "ASIA", "RU", "TR")
REGION = "TW"
from solare import i18n
from solare import APP_DIR as ROOT   # 原始碼＝專案資料夾；exe＝exe 所在資料夾
CONFIG_PATH = os.path.join(ROOT, "config.json")
# 快取放專案根目錄的 cache/（本模組在 solare/ 底下）
CACHE_DIR = os.path.join(ROOT, "cache")


class AdvisorError(RuntimeError):
    """給 GUI 接的錯誤；CLI 會印出訊息後結束。"""


def set_region(region):
    """切換伺服器（不分大小寫）；不支援的代碼丟 AdvisorError。"""
    global REGION
    r = (region or "TW").upper()
    if r not in REGIONS:
        raise AdvisorError(f"不支援的伺服器：{region}（可用：{', '.join(REGIONS)}）")
    REGION = r
    return r


def read_config():
    """讀 config.json（沒有或格式錯誤時回傳空 dict）。"""
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def config_region():
    """config.json 裡設定的伺服器，沒設定就是 TW。"""
    return read_config().get("region") or "TW"


def write_json(path, obj, **kw):
    """先寫暫存檔再取代：寫到一半被強制關閉也不會留下壞檔。"""
    if os.path.dirname(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, **kw)
    os.replace(tmp, path)


def cache_path(kind, nick, legacy=None):
    """cache/<kind>_<伺服器>_<名字>.json。不同伺服器可能有同名的家族，所以檔名帶伺服器代碼。
    舊版只有台服、檔名沒有伺服器代碼（legacy）：台服第一次用到時直接改名沿用，不重抓。"""
    safe = "".join(ch if ch.isalnum() else "_" for ch in nick)
    path = os.path.join(CACHE_DIR, f"{kind}_{REGION}_{safe}.json")
    old = os.path.join(CACHE_DIR, legacy or f"{kind}_{safe}.json")
    if REGION == "TW" and not os.path.exists(path) and os.path.exists(old):
        os.replace(old, path)
    return path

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


def grab_known(class_type, branch):
    """抓技能不能確定：職業已知，且分支已知或兩個分支抓技一樣（例如單一型態職業）。"""
    if class_type is None:
        return False
    a, s = GRAB.get(class_type, (0, 0))
    return a == s or branch in (AWAKENING, SUCCESSION)


def class_label(class_type, branch):
    """職業名＋分支，依顯示語言（i18n.LANG）：羽士(覺)／Woosa (Awk)。單一型態職業不加分支。"""
    from solare import i18n
    name = i18n.class_name(class_type)
    if class_type in SINGLE_FORM:
        return name
    short = i18n.BRANCH_SHORT[i18n.LANG].get(branch, "?")
    return f"{name} ({short})" if i18n.LANG == "en" else f"{name}({short})"


# ---------------------------------------------------------------- 規則參數
RULES = {
    "rating_gap_hard": 150,     # 隊友比你低這麼多分 → 直接退（2026-12-01 回測 298 場：新增 18 場勝率 22%，不設分數下限）
    "zero_grab_remind": -0.05,  # 你自己的「0 抓影響」≤ 此值才提醒 0 抓（每個人不同：有人 0 抓陣容反而不吃虧）
    "recent_n": 20,             # 近期勝率看幾場
    "recent_low": 0.40,         # 近期勝率低於此 → -1
    "recent_min_games": 10,     # 近期場數不足就不判斷
    "opp_gap": 150,             # 對手比你高／低這麼多分 → 開打後在他的血條旁提示
    "class_score": False,       # 職業相性是否計分。樣本外回測（2026-12-01）預測不了勝負，只當參考資訊顯示
    "class_good": 0.08,         # 調整後勝率差 ≥ +8% → 加分職業
    "class_bad": -0.08,         # 調整後勝率差 ≤ -8% → 扣分職業
    "shrink_k": 10,             # 個人資料要多少場才算可信（越大越保守）
    "class_min_games": 8,       # 自己＋參考玩家合計至少幾場，才拿職業相性來加減分
    "leave_at": -2,             # 總分 ≤ 此值 → 提醒「當前隊友相性不佳」
    "alt_max": 2,               # 練角：這場的職業在他近期場次中出現 ≤ 此次數
    "alt_min_recent": 10,       # 近期場次少於此數不判斷練角（資料不足）
}
ALT_MAX_RANGE = range(0, 6)     # 練角門檻可選 0～5 場（大數據每個門檻都有算）

# 其他語言的遊戲畫面關鍵字（config.json 的 "keywords"，加在內建繁中關鍵字之後）
KEYWORDS = {"waiting": [], "voice_panel": [], "solare_panel": [], "arena_server": []}

# 各種提醒的開關（config.json 的 "hints"）
HINTS = {
    "blacklist": True,      # 黑名單隊友
    "rating_gap": True,     # 隊友分數落差
    "zero_grab": True,      # 我方 0 抓
    "recent_wr": False,     # 隊友近期勝率偏低（預設關：由使用者看「規則效果」自己決定）
    "alt_class": True,      # 隊友可能在練角（大數據：勝率約低 7%，所有人通用）
    "opp_high": True,       # 開打後：對手比你高很多（含「注意保護」）
    "opp_low": True,        # 開打後：對手比你低很多（可優先針對）
    "opp_alt": True,        # 開打後：對手可能在練角（可優先針對）
}


RULE_KEYS = ("rating_gap_hard", "opp_gap", "zero_grab_remind", "recent_low", "class_score", "alt_max")
DEFAULTS = {"rules": {k: RULES[k] for k in RULE_KEYS}, "hints": dict(HINTS)}   # 主視窗「恢復預設值」用


def with_defaults(cfg):
    """補上預設的設定欄位（說明在 config_說明.txt），不改變已設定的值；舊版留下的「_」說明欄位會移除。"""
    cfg = {k: v for k, v in cfg.items() if not k.startswith("_")}
    cfg.setdefault("region", "TW")
    cfg.setdefault("hint_language", "zh-TW")
    hints = {k: v for k, v in (cfg.get("hints") or {}).items() if not k.startswith("_")}
    rules = {k: v for k, v in (cfg.get("rules") or {}).items() if not k.startswith("_")}
    cfg["hints"] = {**{k: HINTS[k] for k in HINTS}, **hints}
    cfg["rules"] = {**{k: RULES[k] for k in RULE_KEYS}, **rules}
    cfg["obs"] = {"enabled": False, "port": 8765, **(cfg.get("obs") or {})}
    return cfg


def apply_settings(cfg):
    """套用使用者設定（config.json）：門檻 "rules"、提醒開關 "hints"、顯示語言 "hint_language"。
    型別不對或不認得的欄位不採用，回傳提示訊息列表（呼叫端顯示給使用者）。"""
    from solare import i18n
    warnings = []
    for k, v in (cfg.get("rules") or {}).items():
        if k.startswith("_"):            # 「_」開頭是說明文字
            continue
        if k not in RULES:
            warnings.append(f"rules.{k}：不認得的設定，已忽略")
        elif isinstance(RULES[k], bool):
            if isinstance(v, bool):
                RULES[k] = v
            else:
                warnings.append(f"rules.{k}：要填 true 或 false，改用預設值 {RULES[k]}")
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            RULES[k] = type(RULES[k])(v) if isinstance(RULES[k], int) and float(v).is_integer() else v
        else:
            warnings.append(f"rules.{k}：要填數字，改用預設值 {RULES[k]}")
    for k, v in (cfg.get("hints") or {}).items():
        if k.startswith("_"):
            continue
        if k not in HINTS:
            warnings.append(f"hints.{k}：不認得的提醒，已忽略（可用：{'、'.join(HINTS)}）")
        elif isinstance(v, bool):
            HINTS[k] = v
        else:
            warnings.append(f"hints.{k}：要填 true 或 false，維持開啟")
    for k, v in (cfg.get("keywords") or {}).items():
        if k not in KEYWORDS:
            warnings.append(f"keywords.{k}：不認得（可用：{'、'.join(KEYWORDS)}）")
        elif isinstance(v, list) and all(isinstance(x, str) for x in v):
            KEYWORDS[k] = [x for x in v if x.strip()]
        else:
            warnings.append(f"keywords.{k}：要填文字列表，例如 [\"Arena of Solare\"]")
    lang = cfg.get("hint_language", "zh-TW")
    if lang not in i18n.LANGS:
        warnings.append(f"hint_language：只支援 {'、'.join(i18n.LANGS)}，改用 zh-TW")
    i18n.set_lang(lang)
    return warnings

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
        raise AdvisorError(i18n.t("err_deadline"))


def _retry_after(e):
    # Retry-After 可能是秒數或 HTTP 日期；日期格式就保守等 5 秒
    try:
        return max(1, int(e.headers.get("Retry-After", "5")))
    except ValueError:
        return 5


def api_key():
    """API key：config.json 的 api_key（主視窗「設定」頁填的）；沒有回傳 None。"""
    return str(read_config().get("api_key") or "").strip() or None


def api_get(path, params=None, key=None):
    """GET，60 秒滑動視窗限速，遇到 429 會依 Retry-After 重試；統計送出次數與剩餘額度。
    可多執行緒同時呼叫（同時查多位玩家）：限速計數與統計用 _lock 保護，網路請求本身不鎖。
    key：指定用哪把 key（主視窗「測試連線」測還沒儲存的 key）；None＝config.json 的。"""
    key = key or api_key()
    if not key:
        raise AdvisorError(i18n.t("err_no_key"))
    if _stats["daily_remaining"] is not None and _stats["daily_remaining"] < DAILY_RESERVE:
        raise AdvisorError(i18n.t("err_quota", n=_stats["daily_remaining"]))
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
            raise AdvisorError(i18n.t("err_conn", e=e.reason))
        except (OSError, ValueError) as e:     # 讀回應時連線被切斷、逾時、回應不完整
            raise AdvisorError(i18n.t("err_conn", e=e))
    raise AdvisorError(i18n.t("err_retries"))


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


_MATRIX = {}


def class_matrix():
    """職業對職業相性表（tools/build_class_matrix.py 產生、隨程式發佈）；沒有這個伺服器的表時回傳空的。"""
    if REGION not in _MATRIX:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"class_matrix_{REGION}.json")
        try:
            with open(path, encoding="utf-8") as f:
                _MATRIX[REGION] = json.load(f)
        except (OSError, ValueError):
            _MATRIX[REGION] = {}
    return _MATRIX[REGION]


def matrix_value(my_key, other_key, side="mates"):
    """大數據：自己職業（"職業:分支"）跟對方職業同隊（mates）或對戰（enemies）時的 (勝率差, 場數)；沒有資料 (0.0, 0)。"""
    v = class_matrix().get(side, {}).get(my_key, {}).get(other_key)
    return (v[0], v[1]) if v else (0.0, 0)


def matrix_rule(key):
    """大數據的通用規則回測結果（例：練角）：{"n", "wr", "diff"}；沒有回傳 None。"""
    return class_matrix().get("rules", {}).get(key)


def alt_big(max_n=None):
    """大數據的練角效果（門檻＝近 20 場這個職業 ≤ max_n 場，預設用目前設定）：{"n", "wr", "diff"}；沒有回傳 None。"""
    max_n = RULES["alt_max"] if max_n is None else max_n
    by_max = matrix_rule("alt_class_by_max")
    if by_max:
        return by_max.get(str(max_n))
    return matrix_rule("alt_class") if max_n == 2 else None


def class_recent_count(card):
    """這場的職業在他近期場次中出現幾次；職業未知或近期場次太少（資料不足）回傳 None。"""
    rows = card.get("recent") or []
    if card.get("class") is None or len(rows) < RULES["alt_min_recent"]:
        return None
    return sum(1 for r in rows if r[0] == card["class"])


def alt_games(card):
    """練角：這場的職業在他近期場次中出現幾次；≤ RULES["alt_max"] 才回傳次數，否則 None。
    分數是家門共用的，練新職業時仍用主職業的分數配對。"""
    n = class_recent_count(card)
    return n if n is not None and n <= RULES["alt_max"] else None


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
        prior = ps / (pn + k)  # 參考資料也往 0 收斂，避免幾場就下結論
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
    write_json(cache_path("profile", p["nick"], f"profile_{p['nick']}.json"), p, indent=1)


def load_profile(nick):
    path = cache_path("profile", nick, f"profile_{nick}.json")
    if not os.path.exists(path):
        raise AdvisorError(i18n.t("err_no_profile", nick=nick, region=REGION))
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
    """回傳 ("打" 或 "退出", 原因列表)。"打"／"退出" 是內部值（＝沒有／有提醒），判斷紀錄與回測用；
    原因是 i18n.Line（帶 tag），畫面上的提醒標題由 session.headlines() 依 tag 產生。
    觸發的固定提醒放在列表最前面（review_decisions 依第一行分類）。各提醒可用 HINTS 關閉。"""
    from solare.i18n import Line
    R, score, log, hard = RULES, 0, [], []

    for t, r in zip(mates, mate_ratings):
        if (HINTS["rating_gap"] and my_rating is not None and r is not None
                and my_rating - r >= R["rating_gap_hard"]):
            hard.append(Line("gap", "rating_gap", nick=t["nick"], r=r, d=f"{my_rating - r:.0f}", g=R["rating_gap_hard"]))
    # 分數抓不到時分差規則等於沒檢查，要讓使用者知道
    if HINTS["rating_gap"]:
        if my_rating is None:
            log.append(Line("my_rating_unknown"))
        for t, r in zip(mates, mate_ratings):
            if r is None:
                log.append(Line("mate_rating_unknown", nick=t["nick"]))

    if HINTS["alt_class"]:
        for t in mates:
            n = alt_games(t)
            if n is not None:
                hard.append(Line("alt", "alt_class", nick=t["nick"], m=len(t["recent"]), n=n,
                                 cls=i18n.class_name(t["class"])))

    mc, mb = profile["my_class"]
    grabs = has_grab(mc, mb) + sum(has_grab(t["class"], t["branch"]) for t in mates if grab_known(t["class"], t["branch"]))
    unknown = any(not grab_known(t["class"], t["branch"]) for t in mates)
    if not HINTS["zero_grab"]:
        pass
    elif grabs == 0 and unknown:
        log.append(Line("class_unknown"))
    elif grabs == 0:
        # 依你自己的紀錄：0 抓時勝率比平時低多少（已做樣本收斂，0 抓場次少時接近 0、不會亂提醒）
        z = profile.get("zero_grab_adj") or 0.0
        if z <= R["zero_grab_remind"]:
            hard.append(Line("zero_remind", "zero_grab", z=f"{z:+.0%}"))
        else:
            log.append(Line("zero_quiet", z=f"{z:+.0%}"))

    class_pts = recent_pts = 0          # 職業相性、近期勝率各扣了幾分（決定總分的標題）
    for t in mates:
        if t["class"] is not None:
            adj = profile["class_adj"].get(f"{t['class']}:{t['branch']}")
            if adj and adj[1] + adj[2] >= R["class_min_games"]:
                v = adj[0]
                pts = 1 if v >= R["class_good"] else -1 if v <= R["class_bad"] else 0
                cls = class_label(t["class"], t["branch"])
                if not R["class_score"]:
                    log.append(Line("class_ref", nick=t["nick"], cls=cls, v=f"{v:+.0%}"))
                elif pts:
                    score += pts
                    class_pts += pts
                    log.append(Line("class_pts", nick=t["nick"], cls=cls, v=f"{v:+.0%}", pts=f"{pts:+d}"))
        if (HINTS["recent_wr"] and t["recent_wr"] is not None and t["recent_n"] >= R["recent_min_games"]
                and t["recent_wr"] < R["recent_low"]):
            score -= 1
            recent_pts -= 1
            log.append(Line("recent_low", nick=t["nick"], n=t["recent_n"], wr=f"{t['recent_wr']:.0%}"))

    if score <= R["leave_at"]:
        # 標題依實際扣最多分的是哪一項（相性計分打開時，扣分也可能全部來自近期勝率）
        key, tag = ("total_class", "class") if class_pts < 0 and class_pts <= recent_pts else ("total_recent", "recent_wr")
        log.append(Line(key, tag, s=score, t=R["leave_at"]))
    else:
        log.append(Line("total", s=score))
    return ("退出" if hard or score <= R["leave_at"] else "打"), hard + log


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
    # 每個子指令都可加 --region；沒給就用 config.json 的設定（預設 TW）
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--region", default=None, help=f"伺服器：{'/'.join(REGIONS)}（預設讀 config.json，沒有就 TW）")
    p1 = sub.add_parser("profile", parents=[common])
    p1.add_argument("nick")
    p1.add_argument("--ref", action="append", default=[], help="同職業參考玩家，可多個")
    p1.add_argument("--games", type=int, default=200, help="最多抓幾場，整季可設 600")
    p1.add_argument("--min-rating", type=int, default=None, help="只用開打前分數 >= 此值的場次，例如 1350")
    p1.add_argument("--current-rating", type=int, default=None, help="你目前的分數（抓不到時手動指定）")
    p2 = sub.add_parser("check", parents=[common])
    p2.add_argument("nick")
    p2.add_argument("mates", nargs=2)
    p3 = sub.add_parser("classes", parents=[common], help="列出個人檔案裡所有隊友職業的相性（不連網）")
    p3.add_argument("nick")
    p3.add_argument("--all", action="store_true", help="連樣本不足的也列出")
    a = ap.parse_args()
    set_region(a.region or config_region())
    for w in apply_settings(read_config()):
        print("[設定]", w)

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
        from solare.session import headlines
        for h in headlines(verdict, log) or ["目前沒有需要特別注意的地方"]:
            print("⚠", h)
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
