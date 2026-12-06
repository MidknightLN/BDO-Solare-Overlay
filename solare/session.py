"""進場判斷流程：OCR 候選名字 → API 驗證 → 套規則。另含判斷紀錄（規格第 8 節）。"""
import json
import os
import time

from solare import advisor as A
from solare import i18n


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
    """/players 回應 → (顯示資料, 目前分數)。近期場次的 allies 含本人，取出職業／分支／勝負。
    回應可能有更多場（複盤用），這裡只看最近 RULES["recent_n"] 場。"""
    nick = d["user_nickname"]
    rows = []
    for m in d.get("matches", [])[:A.RULES["recent_n"]]:
        me = next((p for p in m.get("allies", []) if p["user_nickname"] == nick), None)
        if me:
            rows.append({"user_nickname": nick, "team": 0, "is_winner": m["is_winner"],
                         "class_type": me["class_type"], "skill_branch_type": me["skill_branch_type"]})
    card = card_from_matches(nick, [{"participants": [r]} for r in rows])
    card["recent"] = [(r["class_type"], r["skill_branch_type"], bool(r["is_winner"])) for r in rows]
    if card["class"] is None and d.get("class_type") is not None:   # 沒有近期場次：用玩家頁的職業
        card["class"], card["branch"] = d["class_type"], d.get("skill_branch_type")
    card["verified"] = True
    card["rating_estimated"] = bool(d.get("rating_is_estimated"))
    return card, d.get("rank_rating")


MAX_TRIES_PER_PLAYER = 2   # 每個人最多查幾種寫法（省額度；字要先在 OCR 端讀準）


MATE_MIN_RATIO = 0.5   # 開打後我方欄的名字跟等待時的隊友至少要這麼像（difflib 比例）才直接對上


def match_mates(rows, mates, min_ratio=MATE_MIN_RATIO):
    """開打後我方欄（不含自己）的列 → 等待時確定的隊友：{列索引: 隊友索引}。
    rows = [(最可能寫法, y, 所有寫法, ...)]，mates = [(資料, 分數)]。
    每列取所有寫法跟隊友名字最高的相似比例，由最像的開始一對一配對，低於 min_ratio 的不配（交給 API 查）。"""
    from difflib import SequenceMatcher
    scores = []
    for i, r in enumerate(rows):
        spellings = (r[2] if len(r) > 2 and r[2] else None) or [r[0]]
        for j, (card, _) in enumerate(mates):
            nick = card["nick"].lower()
            s = max(SequenceMatcher(None, sp.lower(), nick).ratio() for sp in spellings)
            if s >= min_ratio:
                scores.append((s, i, j))
    out, used = {}, set()
    for s, i, j in sorted(scores, reverse=True):
        if i not in out and j not in used:
            out[i] = j
            used.add(j)
    return out


def find_known(spellings, known, exact=False):
    """known 裡對得上這組寫法的紀錄：先找查得到的（完全相同優先，再找錯字版），再找完全相同寫法的查無此人。
    順序很重要：手動改正後 known 同時有「錯字、查無此人」和「正確、查得到」兩筆，要優先用查得到的。
    exact：只認完全相同（不分大小寫）——使用者手動輸入的名字，不能被換成 ID 很像的另一個人。"""
    low = [s.lower() for s in spellings]
    verified = [k for k in known if k[0].get("verified")]
    hit = next((k for k in verified if k[0]["nick"].lower() in low), None)
    if hit is None and not exact:
        hit = next((k for k in verified if any(similar(s, k[0]["nick"]) for s in spellings)), None)
    return hit or next((k for k in known if k[0]["nick"] in spellings), None)


def lookup(nick, known, progress=lambda msg: None, try_confusable=True, exact=False):
    """查一位玩家 → (資料, 分數)。一次 /players 請求就拿到分數＋近 20 場。
    known = 本場已查過的 [(資料, 分數)]，對得上就沿用、不重打 API；新查的結果（含查不到的）會加進 known。
    try_confusable：查不到時再試 1 種 l↔I 換字（只在沒有其他寫法可試時開，省額度）。
    exact：手動輸入的名字，只沿用完全相同的（見 find_known）。"""
    hit = find_known([nick], known, exact)
    if hit:
        return hit
    from solare import review
    progress(i18n.t("querying", names=nick))
    d = A.fetch_player(nick, review.FETCH_N)      # 同一次請求：近 20 場給提醒用，其餘算複盤的平常數字
    if d is None and try_confusable:
        for alt in confusable_variants(nick, limit=1):
            progress(i18n.t("querying", names=alt))
            d = A.fetch_player(alt, review.FETCH_N)
    if d is None:                       # 404：查無此人（多半是 OCR 錯字或隱藏玩家）
        card, rating = card_from_matches(nick, []), None
        card["verified"] = False
    else:
        card, rating = card_from_player(d)
        from solare import names
        names.remember_seen([card["nick"]])      # 記住遇過的人（之後 OCR 讀錯可以快速比對）
        try:
            review.remember(card["nick"], d.get("matches", []))
        except (OSError, KeyError, TypeError, ValueError):
            pass                                  # 複盤資料存不了不影響進場提醒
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
        progress(i18n.t("querying", names=i18n.t("list_sep").join(n for n, _ in todo)))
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
    """開打後隊伍欄的玩家 → [(資料, 分數, y比例)]。rows = detector 的 (最可能寫法, y, 所有寫法[, 圖示職業])。
    進場時查過的隊友在 known 裡，直接沿用；其他人每人最多查 2 種寫法。圖示認得出職業時以圖示為準。"""
    results = resolve_groups([r[2] or [r[0]] for r in rows], known, progress)
    out = []
    for (card, rating), r in zip(results, rows):
        icon_cls = r[3] if len(r) > 3 else None
        out.append((with_icon_class(card, icon_cls), rating, r[1]))
    return out


def with_manual_class(card, choice):
    """使用者手動選的職業 choice = (職業, 分支) 或 None：用近期紀錄重算這個職業的比例與勝率。
    回傳新的 dict（不改到 known 裡共用的資料）。"""
    rows = card.get("recent") or []
    if choice is None:
        return dict(card, **{"class": None, "branch": None, "class_manual": True,
                             "share": None, "class_wr": None, "class_n": 0})
    c, b = choice
    same = [r for r in rows if r[0] == c and (r[1] == b or c in A.SINGLE_FORM)]
    return dict(card, **{"class": c, "branch": b, "class_manual": True,
                         "share": len(same) / len(rows) if rows else None,
                         "class_wr": sum(r[2] for r in same) / len(same) if same else None,
                         "class_n": len(same)})


def with_icon_class(card, icon_cls):
    """職業以圖示為準；覺醒／繼承依他近期玩這個職業時哪個分支多（單一型態職業不用分）。
    圖示認不出來、或使用者手動選過職業時不變。回傳新的 dict（不改到 known 裡共用的資料）。"""
    if icon_cls is None or card.get("class_manual"):
        return card
    from collections import Counter
    card = dict(card, class_src="icon")
    rows = card.get("recent") or []
    same = [r for r in rows if r[0] == icon_cls]
    if icon_cls in A.SINGLE_FORM:
        branch = A.SINGLE_FORM[icon_cls]
    elif same:
        branch = Counter(r[1] for r in same).most_common(1)[0][0]
    else:
        branch = None                      # 近期沒玩過這個職業：分支未知（可手動選）
    mine = [r for r in same if branch is None or r[1] == branch or icon_cls in A.SINGLE_FORM]
    card.update({"class": icon_cls, "branch": branch,
                 "share": len(mine) / len(rows) if rows else None,
                 "class_wr": sum(r[2] for r in mine) / len(mine) if mine else None,
                 "class_n": len(mine)})
    return card


def refresh_profile(profile):
    """每場結束後重算相性：只查自己最新場次（1 次請求），參考玩家用本機快取。
    API 還沒出現新場次 → 回傳 None（呼叫端稍後再試）；有新場次 → 回傳重建並存檔的新個人檔案。"""
    from solare import history
    nick = profile["nick"]
    p = profile.get("params") or {"refs": profile.get("refs", []), "total": 600, "min_rating": None}
    before = history.latest_record(nick)
    history.update(nick, p["total"])
    if history.latest_record(nick) == before:
        return None
    new = A.build_profile(nick, p["refs"], p["total"], p["min_rating"], offline={nick, *p["refs"]})
    A.save_profile(new)
    return new


def compat_value(profile, cls, branch):
    """你（目前職業）跟這個職業同隊的相性（調整後勝率差），只用你自己同隊過的場次；
    職業未知或沒同隊過回傳 None（懸浮面板顯示「無紀錄」）。"""
    if cls is None or branch is None:
        return None
    adj = (profile or {}).get("class_adj", {}).get(f"{cls}:{branch}")
    return adj[0] if adj and adj[1] > 0 else None


def is_blacklisted(nick, blacklist):
    """黑名單比對：不分大小寫；名字 3 字以上時也容許 OCR 錯一個字。"""
    if not nick or nick == "?":
        return False
    return any(nick.lower() == b.lower() or (len(b) >= 3 and similar(nick, b)) for b in blacklist)


def toggle_blacklist(blacklist, nick, saved=()):
    """標記／取消標記（原地修改 blacklist）：先併入 saved（檔案裡的名單，程式執行中手動編輯加的人也保留），
    名單裡已有這個人（含 OCR 錯一字）就移除，否則加入。回傳 True＝加入、False＝移除。"""
    for b in saved:
        if b not in blacklist:
            blacklist.append(b)
    hit = [b for b in blacklist if is_blacklisted(nick, [b])]
    for b in hit:
        blacklist.remove(b)
    if not hit:
        blacklist.append(nick)
    return not hit


def evaluate(profile, my_rating, mates, ratings, blacklist=()):
    """my_rating：遊戲內索拉雷面板讀到的自己分數；沒有就用個人檔案存的值。
    blacklist：使用者標記過的玩家，隊友中有任何一位 → 提醒（排在最前面）。"""
    from solare.i18n import Line
    if my_rating is None:
        my_rating = profile.get("rating")
    verdict, log = A.decide(profile, my_rating, mates, ratings)
    bad = [m["nick"] for m in mates if is_blacklisted(m.get("nick"), blacklist)] if A.HINTS["blacklist"] else []
    if bad:   # 黑名單排在最前面
        return "退出", [Line("blacklist", "blacklist", data=bad, names=i18n.t("list_sep").join(bad))] + log
    return verdict, log


def headlines(verdict, log):
    """判斷結果 → 面板最上面的提醒文字。沒有提醒回傳空列表。"""
    from solare.i18n import t
    tags = {getattr(s, "tag", None): s for s in log}
    out = []
    if "blacklist" in tags:
        out.append(t("h_blacklist", names=i18n.t("list_sep").join(tags["blacklist"].data)))
    for tag, key in (("rating_gap", "h_gap"), ("zero_grab", "h_zero"), ("alt_class", "h_alt"),
                     ("class", "h_class"), ("recent_wr", "h_recent")):
        if tag in tags:
            out.append(t(key))
    if verdict == "退出" and not out:       # 保險：有提醒但沒有對應的標題時至少不要空白
        out.append(t("h_generic"))
    return out


# ---------------------------------------------------------------- 判斷紀錄
LOG_PATH = os.path.join(A.CACHE_DIR, "decisions.jsonl")


def log_decision(entry):
    """一行一筆 JSON：時間、隊友、建議、原因、最後是打還是退（outcome）。"""
    os.makedirs(A.CACHE_DIR, exist_ok=True)
    entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- 職業圖示學習
def label_from_matches(name, when, matches, window_min=20):
    """名字＋時間 → 那場他實際用的職業代碼（從自己的場次紀錄找時間最近、名字對得上的一場）。
    when 為本地時間 datetime；找不到回傳 None。"""
    from datetime import datetime
    best = None
    for m in matches:
        # API 是 UTC，換成本機時間（不同伺服器、時區都適用）
        t = datetime.fromisoformat(m["match_date"].replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
        gap = abs((t - when).total_seconds())
        if gap > window_min * 60:
            continue
        for p in m.get("allies", []) + m.get("enemies", []):
            if p["user_nickname"].lower() == name.lower() or similar(p["user_nickname"], name):
                if best is None or gap < best[0]:
                    best = (gap, p["class_type"])
    return best[1] if best else None


def learn_names(queue, nick):
    """賽後：這場 OCR 讀到的名字 vs 那場實際的玩家（自己的場次紀錄，不花 API）→ 記下讀錯的對照。
    例：語音面板讀成「月星可」、那場隊友是「泠月星河」→ 下次讀到「月星可」直接查「泠月星河」。"""
    from datetime import datetime
    from solare import history, names
    matches, _ = history.cached(nick)
    added = 0
    for item in queue:
        best = None
        for m in matches:
            t = datetime.fromisoformat(m["match_date"].replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
            gap = abs((t - item["time"]).total_seconds())
            if gap <= 20 * 60 and (best is None or gap < best[0]):
                best = (gap, m)
        if best is None:
            continue
        m = best[1]
        players = [p["user_nickname"] for p in m.get("allies", []) + m.get("enemies", []) if p["user_nickname"] != nick]
        spellings = list(item.get("voice", {})) + [s for sp, _ in item.get("side", []) for s in sp]
        added += names.learn_from_match(spellings, players)
    return added


def learn_icons(queue, nick):
    """賽後學習職業圖示：queue = [{"time": datetime, "voice": {名字: [圖示]}, "side": [(寫法列表, [圖示])]}]。
    用自己的場次紀錄（不花 API）找出每個名字那場的職業，存成指紋樣本。
    回傳 (新增筆數, 還對不到場次、要留著下次再試的項目)。"""
    from solare import history, icons
    matches, _ = history.cached(nick)
    added, keep = 0, []
    for item in queue:
        found = False
        for kind in ("voice", "side"):
            labeled = []
            entries = item.get(kind, {})
            pairs = entries.items() if isinstance(entries, dict) else [(s[0], i) for s, i in entries if s]
            for name, imgs in pairs:
                cls = label_from_matches(name, item["time"], matches)
                if cls is not None:
                    found = True
                    labeled += [(cls, img) for img in imgs]
            added += icons.learn(kind, labeled) if labeled else 0
        if not found:
            keep.append(item)
    return added, keep


VOICE_LABEL_SHARE, VOICE_LABEL_MIN_N = 0.9, 10   # 提前離場時，隊友近期至少幾場、幾成玩同一職業才拿來當標記


def voice_labels_from_cards(cards, icons_for):
    """提前離場（沒有場次紀錄可對）時的語音面板圖示標記：進場時查到的隊友資料。
    cards = [顯示資料]，icons_for(名字) → [圖示]。只收使用者手動選過職業的，
    或近期 VOICE_LABEL_MIN_N 場以上、VOICE_LABEL_SHARE 以上都玩同一職業的（常換職業的不收，避免標錯）。
    回傳 [(職業代碼, 圖示)]。"""
    out = []
    for c in cards:
        cls = c.get("class")
        if cls is None or not c.get("nick") or c["nick"] == "?":
            continue
        sure = c.get("class_manual") or (
            (c.get("recent_n") or 0) >= VOICE_LABEL_MIN_N and (c.get("share") or 0) >= VOICE_LABEL_SHARE)
        if sure:
            out += [(cls, img) for img in icons_for(c["nick"])]
    return out


def _queue_path():
    return os.path.join(A.CACHE_DIR, "icons", "pending.json")


def save_icon_queue(queue):
    """待學清單存到 cache/icons/pending.json（圖示存成 PNG 的 base64），重開程式不會丟。"""
    import base64
    import cv2

    def enc(imgs):
        return [base64.b64encode(cv2.imencode(".png", i)[1].tobytes()).decode("ascii") for i in imgs if i is not None]
    data = [{"time": q["time"].isoformat(),
             "voice": {n: enc(imgs) for n, imgs in q.get("voice", {}).items()},
             "side": [[list(s), enc(imgs)] for s, imgs in q.get("side", [])]} for q in queue]
    try:
        A.write_json(_queue_path(), data)
    except OSError:
        pass


def load_icon_queue():
    """讀回待學清單；檔案不存在或壞掉時回傳空清單。"""
    import base64
    from datetime import datetime
    import cv2
    import numpy as np

    def dec(strs):
        return [cv2.imdecode(np.frombuffer(base64.b64decode(s), np.uint8), cv2.IMREAD_COLOR) for s in strs]
    try:
        with open(_queue_path(), encoding="utf-8") as f:
            data = json.load(f)
        return [{"time": datetime.fromisoformat(q["time"]),
                 "voice": {n: dec(v) for n, v in q.get("voice", {}).items()},
                 "side": [(s, dec(v)) for s, v in q.get("side", [])]} for q in data]
    except (OSError, ValueError, KeyError, TypeError):
        return []


# ---------------------------------------------------------------- 自己的資訊、對手提示
DAY_START_HOUR = 5   # 「今日」從伺服器時間清晨 5 點算起（索拉雷開到半夜、最晚凌晨 1 點，打到半夜還算同一天）
# 各伺服器的時區（UTC 時差，小時）；夏令時間差 1 小時不影響清晨 5 點換日
SERVER_UTC_OFFSET = {"TW": 8, "ASIA": 8, "KR": 9, "JP": 9, "NA": -8, "EU": 0, "SA": -3, "RU": 3, "TR": 3}


def game_day(t, region=None):
    """某個時間點算伺服器的哪一天（t：帶時區的 datetime；不帶時區當本機時間）。"""
    from datetime import timedelta, timezone
    off = SERVER_UTC_OFFSET.get(region or A.REGION, 8)
    return (t.astimezone(timezone.utc) + timedelta(hours=off - DAY_START_HOUR)).date()


def match_day(m, region=None):
    """這場算伺服器的哪一天（API 的 match_date 是 UTC）。"""
    from datetime import datetime
    return game_day(datetime.fromisoformat(m["match_date"].replace("Z", "+00:00")), region)


def my_summary(nick, matches, rating, now=None):
    """自己的資訊（不花 API，用本機場次快取）：職業、分數、近 20 場勝率、今日戰績、目前連勝／連敗。
    matches = history.cached() 的結果（新到舊，已排除練習賽）。"""
    from datetime import datetime
    day = game_day(now or datetime.now().astimezone())
    recent = matches[:A.RULES["recent_n"]]
    today = [m for m in matches if match_day(m) == day]
    streak = 0
    for m in matches:
        if streak and bool(m["is_winner"]) != (streak > 0):
            break
        streak += 1 if m["is_winner"] else -1
    me = next((p for p in matches[0].get("allies", []) if p["user_nickname"] == nick), None) if matches else None
    return {
        "nick": nick, "rating": rating,
        "class": (me["class_type"], me["skill_branch_type"]) if me else None,
        "recent_n": len(recent), "recent_w": sum(1 for m in recent if m["is_winner"]),
        "today_n": len(today), "today_w": sum(1 for m in today if m["is_winner"]),
        "today_pts": sum(m.get("vary_rank_rating") or 0 for m in today),
        "streak": streak,                 # 正數＝連勝場數、負數＝連敗場數
    }


def opponent_hints(mine, enemy, my_rating, gap=None, high=None, low=None, alt=None):
    """開打後對手提示：對手比你高／低 gap 分以上、或可能在練角時標在他的血條旁；有偏高的對手時，
    我方（含自己）分數最低的人：是隊友標「注意保護」，是自己標「注意自保」。
    mine/enemy = [(資料, 分數, y)]，回傳加上 hint 的新列表。自己的分數未知時只標練角。"""
    from solare.i18n import t
    gap = A.RULES["opp_gap"] if gap is None else gap
    high = A.HINTS["opp_high"] if high is None else high
    low = A.HINTS["opp_low"] if low is None else low
    alt = A.HINTS["opp_alt"] if alt is None else alt
    new_enemy, any_high = [], False
    for card, r, y in enemy:
        hint = None
        if my_rating is not None and r is not None and high and r - my_rating >= gap:
            hint, any_high = (t("opp_high", d=r - my_rating), "#f0a020"), True
        elif my_rating is not None and r is not None and low and my_rating - r >= gap:
            hint = (t("opp_low", d=my_rating - r), "#4cc26b")
        n = A.alt_games(card) if alt else None
        if n is not None:
            text = t("opp_alt", n=n)
            hint = (hint[0] + "  " + text, hint[1]) if hint else (text, "#4cc26b")
        new_enemy.append((dict(card, hint=hint) if hint else card, r, y))
    new_mine = list(mine)
    if any_high:
        # 自己的分數用 my_rating（隊伍欄那一列可能沒有分數）
        team = [(i, my_rating if c.get("me") else r) for i, (c, r, _) in enumerate(mine)]
        team = [(i, r) for i, r in team if r is not None]
        if team:
            i = min(team, key=lambda x: x[1])[0]
            c, r, y = mine[i]
            label = t("protect_self") if c.get("me") else t("protect")
            new_mine[i] = (dict(c, hint=(label, "#f0a020")), r, y)
    return new_mine, new_enemy
