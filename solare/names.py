"""遇過的玩家名字：快速比對 OCR 讀到的名字（不花 API）。

Windows OCR 認不出某些字（例「泠月星河」的「泠」怎麼放大都讀不出來，讀成「月星可」），
所以記住：
  - 遇過的人：自己場次紀錄裡的隊友與對手＋這次查到的人（含沒開打就退的場次）
  - 讀錯的名字：手動改正過的、賽後用那場紀錄對出來的（「月星可」→「泠月星河」）
讀到的名字像某個遇過的人（少了前面一兩個字、或錯一個字），就先查那個人。
存在 cache/names_<伺服器>.json（只在本機，不上傳）。
"""
import json
import os
import threading
import time

from solare import advisor as A

_data = None          # {"aliases": {讀錯的寫法: 正確名字}, "seen": {名字: 最後遇到的日期}}
_lock = threading.RLock()   # 隊友是平行查詢的：多條執行緒同時記名字時要排隊寫檔
_index = {}           # 伺服器 → 遇過的名字（含場次紀錄），第一次用到時建立


def _path():
    return os.path.join(A.CACHE_DIR, f"names_{A.REGION}.json")


def load():
    global _data
    if _data is None or _data.get("_region") != A.REGION:
        try:
            with open(_path(), encoding="utf-8") as f:
                _data = json.load(f)
        except (OSError, ValueError):
            _data = {}
        _data.setdefault("aliases", {})
        _data.setdefault("seen", {})
        _data["_region"] = A.REGION
    return _data


def _save():
    d = {k: v for k, v in load().items() if not k.startswith("_")}
    A.write_json(_path(), d)


def remember_alias(wrong, right):
    """記住「OCR 讀成 wrong 的其實是 right」。"""
    if not wrong or not right or wrong == "?" or wrong.lower() == right.lower():
        return
    with _lock:
        d = load()
        if d["aliases"].get(wrong) != right:
            d["aliases"][wrong] = right
            _save()
        remember_seen([right])


def remember_seen(names):
    """記住遇過的人（API 查得到的名字）。"""
    with _lock:
        d = load()
        today = time.strftime("%Y-%m-%d")
        new = [n for n in names if n and n != "?" and d["seen"].get(n) != today]
        for n in new:
            d["seen"][n] = today
        if new:
            _save()
            if A.REGION in _index:              # 名單已建好：直接加進去，不用重讀場次紀錄
                _index[A.REGION].update(new)


def known_names(my_nick=None, refresh=False):
    """遇過的名字（集合）：自己場次紀錄裡的所有玩家＋記下來的。賽後重算相性時呼叫 refresh=True 更新。"""
    if refresh or A.REGION not in _index:
        names = set(load()["seen"])
        if my_nick:
            from solare import history
            ms, _ = history.cached(my_nick)
            for m in ms:
                for p in m.get("allies", []) + m.get("enemies", []):
                    names.add(p["user_nickname"])
            names.discard(my_nick)
        names.discard("Adventurer")          # 隱私設定隱藏的玩家
        _index[A.REGION] = names
    return _index[A.REGION]


def match(spelling, known):
    """OCR 讀到的寫法 → 最可能的遇過的名字；沒有夠像的回傳 None。
    規則（由嚴到寬，同一級有兩個以上候選就不猜）：
      1. 讀錯過（記下來的對照）
      2. 完全一樣（不分大小寫）
      3. 錯一個字、多或少一個字（3 字以上）
      4. 少了前面一兩個字（OCR 漏讀開頭，3 字以上；剩下的部分可再錯一個字）"""
    from solare.session import similar
    if not spelling:
        return None
    alias = load()["aliases"].get(spelling)
    if alias:
        return alias
    low = spelling.lower()
    for k in known:
        if k.lower() == low:
            return k
    if len(spelling) < 3:
        return None
    level3 = [k for k in known if similar(spelling, k)]
    if len(level3) == 1:
        return level3[0]
    if level3:
        return None
    level4 = [k for k in known if 1 <= len(k) - len(spelling) <= 2
              and (k.lower().endswith(low) or similar(spelling, k[len(k) - len(spelling):]))]
    return level4[0] if len(level4) == 1 else None


def expand(groups, my_nick=None):
    """groups = [[寫法…], …]（每組一人）→ 每組最前面加上「最可能是哪個遇過的人」（找得到時）。
    查詢時會先查這個名字，查不到再查 OCR 的寫法（每人最多 2 次，不會多花額度）。"""
    known = known_names(my_nick)
    out = []
    for g in groups:
        hit = next((m for m in (match(s, known) for s in g) if m), None)
        if hit and hit not in g:
            g = [hit] + list(g)
        elif hit:
            g = [hit] + [s for s in g if s != hit]
        out.append(g)
    return out


def learn_from_match(spellings, players):
    """賽後：這場 OCR 讀到的寫法 vs 那場實際的玩家名字 → 記下讀錯的對照。回傳新增幾筆。
    只在這場的 5 個人裡比對（範圍小，不會對錯人）。"""
    players = [p for p in players if p and p != "Adventurer"]
    remember_seen(players)
    added = 0
    known = set(players)
    for s in spellings:
        if not s or s in known or any(s.lower() == p.lower() for p in players):
            continue
        d = load()
        if s in d["aliases"]:
            continue
        hit = match(s, known)
        if hit:
            remember_alias(s, hit)
            added += 1
    return added
