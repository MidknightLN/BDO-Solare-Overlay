"""進場判斷流程：OCR 候選名字 → API 驗證 → 套規則。另含判斷紀錄（規格第 8 節）。"""
import json
import os
import time

from solare import advisor as A


def similar(a, b):
    """OCR 錯字版本：長度相同只差一個字，或多／漏一個字（例：甲乙丙丁戊己 / 甲丙丁戊己）。
    不分大小寫（API 名字不分大小寫；OCR 常把 TekoWzW 讀成 TeKOWzW）。"""
    a, b = a.lower(), b.lower()
    if a == b:
        return True
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    if abs(len(a) - len(b)) == 1:
        s, l = sorted((a, b), key=len)
        return any(l[:i] + l[i + 1:] == s for i in range(len(l)))
    return False


def card_from_matches(nick, recent):
    """一位玩家的顯示資料（需求：分數另查、最常玩的職業＋分支、該職業近期勝率、抓技）。
    職業＋分支取近期最常出現的組合（換職業時以紀錄為準，UI 可手動改）。"""
    from collections import Counter
    rows = [A._me(m, nick) for m in recent]
    t = {"nick": nick, "class": None, "branch": None, "share": None,
         "recent_wr": None, "recent_n": len(rows), "class_wr": None, "class_n": 0}
    if not rows:
        return t
    t["recent_wr"] = sum(int(p["is_winner"]) for p in rows) / len(rows)
    (c, b), n = Counter((p["class_type"], p["skill_branch_type"]) for p in rows).most_common(1)[0]
    same = [p for p in rows if p["class_type"] == c and p["skill_branch_type"] == b]
    t.update({"class": c, "branch": b, "share": n / len(rows),
              "class_wr": sum(int(p["is_winner"]) for p in same) / len(same), "class_n": len(same)})
    return t


CONFUSABLE = (("l", "I"), ("0", "O"))   # OCR 常見混淆：小寫 L ↔ 大寫 i、零 ↔ 大寫 o


def confusable_variants(nick, limit=2):
    """查無此人時要再試的寫法：l↔I、0↔O 各整串互換一次，最多 limit 個。
    （API 名字不分大小寫，所以只有 l↔I 這種「不同字母」的混淆需要換字）"""
    out = []
    for a, b in CONFUSABLE:
        for x, y in ((a, b), (b, a)):
            if x in nick:
                v = nick.replace(x, y)
                if v != nick and v not in out:
                    out.append(v)
    return out[:limit]


def card_from_player(d):
    """/players 回應 → (顯示資料, 目前分數)。近期場次的 allies 含本人，取出職業／分支／勝負。"""
    nick = d["user_nickname"]
    rows = []
    for m in d.get("matches", []):
        me = next((p for p in m.get("allies", []) if p["user_nickname"] == nick), None)
        if me:
            rows.append({"user_nickname": nick, "team": 0, "is_winner": m["is_winner"],
                         "class_type": me["class_type"], "skill_branch_type": me["skill_branch_type"]})
    card = card_from_matches(nick, [{"participants": [r]} for r in rows])
    if card["class"] is None and d.get("class_type") is not None:   # 沒有近期場次：用玩家頁的職業
        card["class"], card["branch"] = d["class_type"], d.get("skill_branch_type")
    card["verified"] = True
    card["rating_estimated"] = bool(d.get("rating_is_estimated"))
    return card, d.get("rank_rating")


MAX_TRIES_PER_PLAYER = 2   # 每個人最多查幾種寫法（省額度；字要先在 OCR 端讀準）


def find_known(spellings, known):
    """known 裡對得上這組寫法的紀錄：先找查得到的（錯字版也算），再找完全相同寫法的查無此人。
    順序很重要：手動改正後 known 同時有「錯字、查無此人」和「正確、查得到」兩筆，要優先用查得到的。"""
    for k in known:
        if k[0].get("verified") and any(s.lower() == k[0]["nick"].lower() or similar(s, k[0]["nick"])
                                        for s in spellings):
            return k
    return next((k for k in known if k[0]["nick"] in spellings), None)


def lookup(nick, known, progress=lambda msg: None, try_confusable=True):
    """查一位玩家 → (資料, 分數)。一次 /players 請求就拿到分數＋近 20 場。
    known = 本場已查過的 [(資料, 分數)]，對得上就沿用、不重打 API；新查的結果（含查不到的）會加進 known。
    try_confusable：查不到時再試 1 種 l↔I 換字（只在沒有其他寫法可試時開，省額度）。"""
    hit = find_known([nick], known)
    if hit:
        return hit
    progress(f"查詢 {nick}…")
    d = A.fetch_player(nick, A.RULES["recent_n"])
    if d is None and try_confusable:
        for alt in confusable_variants(nick, limit=1):
            progress(f"查詢 {alt}…")
            d = A.fetch_player(alt, A.RULES["recent_n"])
    if d is None:                       # 404：查無此人（多半是 OCR 錯字或隱藏玩家）
        card, rating = card_from_matches(nick, []), None
        card["verified"] = False
    else:
        card, rating = card_from_player(d)
    known.append((card, rating))
    return card, rating


PLACEHOLDER = {"nick": "?", "class": None, "branch": None, "recent_wr": None,
               "recent_n": 0, "verified": False}


def apply_aliases(groups, aliases):
    """使用者手動改正過的名字：某組寫法裡有原本的錯字（或相近寫法）→ 整組換成改正後的名字。"""
    out = []
    for g in groups:
        for wrong, right in aliases.items():
            if any(s == wrong or similar(s, wrong) for s in g):
                g = [right]
                break
        if not any(g[0] == o[0] for o in out):
            out.append(g)
    return out


def resolve_groups(groups, known, progress=lambda msg: None, stop_after=None):
    """每組＝一個人的幾種寫法（最可能的在前）→ 每組的 (資料, 分數)。
    省額度：每組只查最可能的寫法，查不到才試下一種，每人最多 MAX_TRIES_PER_PLAYER 次；
    多組同時查（平行，約 1 秒）。stop_after：已有這麼多組查到就不再查其他組（例如隊友 2 人）。"""
    from concurrent.futures import ThreadPoolExecutor
    for _ in range(MAX_TRIES_PER_PLAYER):
        # 已查到幾個「不同的人」（兩組寫法可能其實是同一人，不能重複算）
        found = len({k[0]["nick"].lower() for g in groups
                     if (k := find_known(g, known)) and k[0].get("verified")})
        if stop_after is not None and found >= stop_after:
            break
        todo = []
        for g in groups:
            k = find_known(g, known)
            if k and k[0].get("verified"):
                continue
            tried = [s for s in g if any(x[0]["nick"] == s for x in known)]
            nxt = next((s for s in g if s not in tried), None)
            if nxt and len(tried) < MAX_TRIES_PER_PLAYER:
                todo.append((nxt, len(g) == 1))        # 只有一種寫法時才試 l↔I 換字
        if not todo:
            break
        progress("查詢 " + "、".join(n for n, _ in todo) + "…")
        if len(todo) == 1:
            lookup(todo[0][0], known, try_confusable=todo[0][1])
        else:
            with ThreadPoolExecutor(max_workers=min(4, len(todo))) as ex:
                list(ex.map(lambda t: lookup(t[0], known, try_confusable=t[1]), todo))
    out = []
    for g in groups:
        k = find_known(g, known)
        if k is None:
            card = card_from_matches(g[0], [])
            card["verified"] = False
            k = (card, None)
        out.append(k)
    return out


def resolve_teammates(groups, known, need=2, progress=lambda msg: None):
    """groups = [[寫法…], …]（每組一人）→ (隊友資料列表, 分數列表)。
    查得到的優先；兩位都查到就不再查其他組；湊不滿用未驗證名字或「?」補。"""
    results = resolve_groups(groups, known, progress, stop_after=need)
    picked = [r for r in results if r[0].get("verified")]
    picked = [r for i, r in enumerate(picked) if not any(r[0]["nick"] == p[0]["nick"] for p in picked[:i])]
    for r in results:
        if len(picked) >= need:
            break
        if not r[0].get("verified") and not any(similar(r[0]["nick"], p[0]["nick"]) for p in picked):
            picked.append(r)
    picked = picked[:need] + [(dict(PLACEHOLDER), None)] * (need - len(picked))
    return [m for m, _ in picked], [r for _, r in picked]


def resolve_side(rows, known, progress=lambda msg: None):
    """開打後隊伍欄的玩家 → [(資料, 分數, y比例)]。rows = detector 的 (最可能寫法, y, 所有寫法)。
    進場時查過的隊友在 known 裡，直接沿用；其他人每人最多查 2 種寫法。"""
    results = resolve_groups([r[2] or [r[0]] for r in rows], known, progress)
    return [(card, rating, y) for (card, rating), (_, y, _) in zip(results, rows)]


def refresh_profile(profile):
    """每場結束後重算相性：只查自己最新場次（1 次請求），參考玩家用本機快取。
    API 還沒出現新場次 → 回傳 None（呼叫端稍後再試）；有新場次 → 回傳重建並存檔的新個人檔案。"""
    from solare import history
    nick = profile["nick"]
    p = profile.get("params") or {"refs": profile.get("refs", []), "total": 600, "min_rating": 1350}
    before = history.latest_record(nick)
    history.update(nick, p["total"])
    if history.latest_record(nick) == before:
        return None
    new = A.build_profile(nick, p["refs"], p["total"], p["min_rating"], offline={nick, *p["refs"]})
    A.save_profile(new)
    return new


def is_blacklisted(nick, blacklist):
    """黑名單比對：不分大小寫；名字 3 字以上時也容許 OCR 錯一個字。"""
    if not nick or nick == "?":
        return False
    return any(nick.lower() == b.lower() or (len(b) >= 3 and similar(nick, b)) for b in blacklist)


def evaluate(profile, my_rating, mates, ratings, blacklist=()):
    """my_rating：遊戲內索拉雷面板讀到的自己分數；沒有就用個人檔案存的值。
    blacklist：使用者標記的雷，隊友中有任何一位 → 固定規則直接建議退（優先於所有其他規則）。"""
    bad = [m["nick"] for m in mates if is_blacklisted(m.get("nick"), blacklist)]
    if bad:
        return "退出", [f"你標記過的雷：{'、'.join(bad)}（黑名單）"]
    if my_rating is None:
        my_rating = profile.get("rating")
    return A.decide(profile, my_rating, mates, ratings)


# ---------------------------------------------------------------- 判斷紀錄
LOG_PATH = os.path.join(A.CACHE_DIR, "decisions.jsonl")


def log_decision(entry):
    """一行一筆 JSON：時間、隊友、建議、原因、最後是打還是退（outcome）。"""
    os.makedirs(A.CACHE_DIR, exist_ok=True)
    entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
