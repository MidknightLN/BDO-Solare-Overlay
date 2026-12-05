"""對戰分析（主視窗「對戰分析」頁用）：只用本機場次快取計算，不花 API。

場次格式＝history.cached() 的 /players 格式（allies 含自己、enemies）。
每場的 rank_rating 是賽後分數；開打前分數＝賽後分數 − 該場加減分。
"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from solare import advisor as A

SESSION_GAP_MIN = 60      # 兩場間隔超過幾分鐘算新的一輪
SESSION_BUCKETS = ((1, 5), (6, 10), (11, 999))


def me_row(m, nick):
    return next((p for p in m.get("allies", []) if p["user_nickname"] == nick), None)


def local_time(m):
    """API 的 UTC 時間 → 本地時間（不帶時區）。"""
    t = datetime.fromisoformat(m["match_date"].replace("Z", "+00:00"))
    return t.astimezone().replace(tzinfo=None)


def game_day(m):
    """這場算哪一天：清晨 session.DAY_START_HOUR 點以前算前一天（索拉雷開到凌晨 1 點，打到半夜還是同一天）。"""
    from solare.session import DAY_START_HOUR
    return (local_time(m) - timedelta(hours=DAY_START_HOUR)).date()


def pre_rating(m, nick):
    p = me_row(m, nick)
    if not p or p.get("rank_rating") is None:
        return None
    return p["rank_rating"] - (m.get("vary_rank_rating") or 0)


def my_classes(ms, nick):
    """自己用過的職業（職業, 分支）→ 場數，多到少。"""
    c = Counter()
    for m in ms:
        p = me_row(m, nick)
        if p:
            c[(p["class_type"], p["skill_branch_type"])] += 1
    return c.most_common()


def filter_matches(ms, nick, cls=None, min_rating=None, start=None, end=None):
    """cls＝(職業, 分支)；min_rating＝開打前分數下限；start／end＝日期（date，含當天；以 game_day 算哪一天）。"""
    out = []
    for m in ms:
        p = me_row(m, nick)
        if not p:
            continue
        if cls and (p["class_type"], p["skill_branch_type"]) != tuple(cls):
            continue
        if min_rating:
            r = pre_rating(m, nick)
            if r is None or r < min_rating:
                continue
        d = game_day(m)
        if (start and d < start) or (end and d > end):
            continue
        out.append(m)
    return out


def overview(ms, nick):
    """總覽：場數、勝場、勝率、分數加減、分數走勢 [(時間, 賽後分數)]（依場次編號舊到新；季初場次的日期不可靠）。"""
    n = len(ms)
    w = sum(1 for m in ms if m["is_winner"])
    series = []
    for m in sorted(ms, key=lambda m: m["record_no"]):
        p = me_row(m, nick)
        if p and p.get("rank_rating") is not None:
            series.append((local_time(m), p["rank_rating"]))
    return {"n": n, "w": w, "wr": w / n if n else None,
            "pts": sum(m.get("vary_rank_rating") or 0 for m in ms), "series": series}


def peak(ms, nick):
    """這些場次裡賽後分數最高的一場 → (分數, 時間)；同分取最早；沒有分數回傳 None。"""
    best = None
    for m in sorted(ms, key=lambda m: m["record_no"]):
        p = me_row(m, nick)
        if p and p.get("rank_rating") is not None and (best is None or p["rank_rating"] > best[0]):
            best = (p["rank_rating"], local_time(m))
    return best


def confidence(n, k=None):
    """可信度 = 場數 / (場數 + k)：low／mid／high（門檻 0.33、0.6）。"""
    k = A.RULES["shrink_k"] if k is None else k
    c = n / (n + k)
    return c, ("high" if c >= 0.6 else "mid" if c >= 0.33 else "low")


def class_table(ms, nick, side="allies", k=None, use_matrix=True):
    """隊友（side="allies"）或對手（"enemies"）的職業：同場出現時你的勝率比平時高或低多少。
    同一場兩位同職業只算一次。
    big＝大數據相性表的勝率差（你這場用的職業對上這個職業；各場平均）；
    調整後＝(勝率差 × 場數 + 先驗 × k) / (場數 + k)。對手：先驗＝大數據值（也依它的場數往 0 收斂），沒有大數據時為 0；
    隊友：先驗固定為 0（大數據的隊友相性預測不了之後的勝負），沒同隊過的職業調整後為 None，只列大數據值。"""
    k = A.RULES["shrink_k"] if k is None else k
    if not ms:
        return []
    base = sum(1 for m in ms if m["is_winner"]) / len(ms)
    side_key = "mates" if side == "allies" else "enemies"
    stat = defaultdict(lambda: [0, 0, 0.0, 0.0, 0])     # 場數、勝場、先驗合計、大數據值合計、有大數據的場數
    for m in ms:
        me = me_row(m, nick)
        my_key = f"{me['class_type']}:{me['skill_branch_type']}" if me else None
        classes = {(p["class_type"], p["skill_branch_type"]) for p in m.get(side, [])
                   if p["user_nickname"] != nick}
        for c in classes:
            s = stat[c]
            s[0] += 1
            s[1] += 1 if m["is_winner"] else 0
            if use_matrix and my_key:
                v, n_big = A.matrix_value(my_key, f"{c[0]}:{c[1]}", side_key)
                if n_big:
                    if side_key == "enemies":
                        s[2] += v * n_big / (n_big + k)
                    s[3] += v
                    s[4] += 1
    rows = []
    for (c, b), (n, w, prior_sum, big_sum, n_big) in stat.items():
        diff = w / n - base
        prior = prior_sum / n
        conf, level = confidence(n, k)
        rows.append({"cls": c, "branch": b, "n": n, "w": w, "wr": w / n, "diff": diff,
                     "adj": (diff * n + prior * k) / (n + k), "conf": conf, "level": level,
                     "big": big_sum / n_big if n_big else None})
    # 你還沒同場過的職業：用大數據補上（以篩選範圍內你最常用的職業為準），所有職業完整顯示
    if use_matrix:
        mine = Counter(f"{p['class_type']}:{p['skill_branch_type']}" for p in (me_row(m, nick) for m in ms) if p)
        if mine:
            my_key = mine.most_common(1)[0][0]
            for key, (v, n_big) in A.class_matrix().get(side_key, {}).get(my_key, {}).items():
                c, b = (int(x) for x in key.split(":"))
                if (c, b) in stat or not n_big:
                    continue
                rows.append({"cls": c, "branch": b, "n": 0, "w": 0, "wr": None, "diff": None,
                             "adj": v * n_big / (n_big + k) if side_key == "enemies" else None,
                             "conf": 0.0, "level": "low", "big": v})
    # 有調整後數值的排前面（大到小），沒同隊過的隊友職業依大數據排在後面
    rows.sort(key=lambda r: (r["adj"] is not None, r["adj"] if r["adj"] is not None else r["big"] or 0),
              reverse=True)
    return rows


def zero_grab(ms, nick):
    """我方（含自己）有沒有抓技：{"zero": (場數, 勝場), "grab": (場數, 勝場)}。"""
    out = {"zero": [0, 0], "grab": [0, 0]}
    for m in ms:
        g = sum(A.has_grab(p["class_type"], p["skill_branch_type"]) for p in m.get("allies", []))
        key = "zero" if g == 0 else "grab"
        out[key][0] += 1
        out[key][1] += 1 if m["is_winner"] else 0
    return {k: tuple(v) for k, v in out.items()}


def sessions(ms, gap_min=SESSION_GAP_MIN):
    """連續遊玩：同一輪（兩場間隔 ≤ gap_min 分鐘）的第幾場 → 勝率。回傳 [(標籤, 場數, 勝場)]。"""
    stat = {b: [0, 0] for b in SESSION_BUCKETS}
    prev, idx = None, 0
    for m in sorted(ms, key=lambda m: m["record_no"]):
        t = local_time(m)
        idx = idx + 1 if prev and 0 <= (t - prev).total_seconds() <= gap_min * 60 else 1
        prev = t
        for b in SESSION_BUCKETS:
            if b[0] <= idx <= b[1]:
                stat[b][0] += 1
                stat[b][1] += 1 if m["is_winner"] else 0
    return [(b, n, w) for b, (n, w) in stat.items()]


# ---------------------------------------------------------------- 規則效果（個人）
# 每條規則：(key, 何時知道, 判斷函式)。"pre"＝開打前就知道（可當進場提醒），"match"＝開打後才知道（只能當打法提示）。
# 判斷函式 f(m, me, ctx) → True/False/None（None＝這場無法判斷，不計入）。
MIN_GAMES = 10            # 觸發場數少於此＝樣本不足


def _pre(p):
    """玩家開打前分數（賽後分數 − 該場加減分）；沒有分數回傳 None。"""
    if p.get("rank_rating") is None:
        return None
    return p["rank_rating"] - (p.get("vary_rank_rating") or 0)


def _grabs(players):
    return sum(A.has_grab(p["class_type"], p["skill_branch_type"]) for p in players)


def _rule_gap(m, me, ctx):
    mine = _pre(me)
    rs = [_pre(p) for p in m.get("allies", []) if p is not me]
    if mine is None or None in rs:
        return None
    return any(mine - r >= A.RULES["rating_gap_hard"] for r in rs)


def _rule_zero(m, me, ctx):
    return _grabs(m.get("allies", [])) == 0


def _rule_session6(m, me, ctx):
    return ctx["session_idx"] >= 6


def _rule_two_losses(m, me, ctx):
    prev = ctx["prev_results"]
    return None if len(prev) < 2 else (not prev[-1] and not prev[-2])


def _rule_enemy_more(m, me, ctx):
    return _grabs(m.get("enemies", [])) - _grabs(m.get("allies", [])) >= 2


def _rule_enemy_three(m, me, ctx):
    return _grabs(m.get("enemies", [])) == 3


RULE_TESTS = (
    ("rating_gap", "pre", _rule_gap),
    ("zero_grab", "pre", _rule_zero),
    ("session6", "pre", _rule_session6),
    ("two_losses", "pre", _rule_two_losses),
    ("enemy_more2", "match", _rule_enemy_more),
    ("enemy_three", "match", _rule_enemy_three),
)


def rule_effects(ms, nick, k=None, gap_min=SESSION_GAP_MIN):
    """每條規則對這位玩家的效果：觸發時勝率 vs 平時。
    回傳 [{"key", "when", "n", "w", "wr", "base", "diff", "adj", "verdict"}]；
    verdict：effective（調整後 ≤ 0 抓提醒門檻，預設 -5%）、none（沒效果）、few（觸發少於 MIN_GAMES 場）。"""
    k = A.RULES["shrink_k"] if k is None else k
    rows = sorted(ms, key=lambda m: m["record_no"])
    if not rows:
        return []
    base = sum(1 for m in rows if m["is_winner"]) / len(rows)
    stat = {key: [0, 0] for key, _, _ in RULE_TESTS}
    prev_t, idx, results = None, 0, []
    for m in rows:
        t = local_time(m)
        idx = idx + 1 if prev_t and 0 <= (t - prev_t).total_seconds() <= gap_min * 60 else 1
        prev_t = t
        me = me_row(m, nick)
        ctx = {"session_idx": idx, "prev_results": results}
        if me:
            for key, _, f in RULE_TESTS:
                if f(m, me, ctx):
                    stat[key][0] += 1
                    stat[key][1] += 1 if m["is_winner"] else 0
        results = results + [bool(m["is_winner"])]
    out = []
    for key, when, _ in RULE_TESTS:
        n, w = stat[key]
        wr = w / n if n else None
        diff = (wr - base) if n else 0.0
        adj = diff * n / (n + k) if n else 0.0
        verdict = "few" if n < MIN_GAMES else "effective" if adj <= A.RULES["zero_grab_remind"] else "none"
        out.append({"key": key, "when": when, "n": n, "w": w, "wr": wr, "base": base,
                    "diff": diff, "adj": adj, "verdict": verdict})
    return out


# ---------------------------------------------------------------- 練角（個人）
# 對手／隊友當時的近期場次不在自己的場次紀錄裡，要靠 overlay 進場時記下的
# 每位隊友「這個職業近期出現幾次」（decisions.jsonl 的 class_recent），再對回那場的勝負。
DECISION_WINDOW = (-5, 40)   # 進場後幾分鐘內的場次才算同一場（API 的時間約在離場後 6 分鐘；長的場次打到 15 分鐘以上）


def read_decisions(path=None):
    """有開打的判斷紀錄（不含查詢統計等其他紀錄）。"""
    import json
    import os
    from solare.session import LOG_PATH
    path = path or LOG_PATH
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return [r for r in rows if not r.get("type") and r.get("outcome") == "打"]


def decision_match(entry, ms):
    """判斷紀錄對到的場次：時間在範圍內、隊友名字對得上（容許 OCR 錯一個字）的最早一場；對不到回傳 None。"""
    from datetime import timedelta
    from solare.session import similar
    t = datetime.strptime(entry["time"], "%Y-%m-%d %H:%M:%S")
    lo, hi = t + timedelta(minutes=DECISION_WINDOW[0]), t + timedelta(minutes=DECISION_WINDOW[1])
    mates = [m["nick"] for m in entry.get("mates", []) if m.get("nick") not in (None, "?")]
    for m in sorted(ms, key=local_time):
        if not lo <= local_time(m) <= hi:
            continue
        names = [p["user_nickname"] for p in m.get("allies", [])]
        if mates and not all(any(similar(x, n) for n in names) for x in mates):
            continue
        return m
    return None


def alt_counts_path(nick):
    """tools.backfill_alt 回補的結果：{場次編號: [隊友1 次數, 隊友2 次數]}。"""
    import os
    from solare.bulk import _safe
    return os.path.join(A.CACHE_DIR, f"alt_counts_{A.REGION}_{_safe(nick)}.json")


def load_alt_counts(nick):
    import json
    try:
        with open(alt_counts_path(nick), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def alt_effect(ms, nick, entries, max_n=None, k=None, counts=None):
    """練角規則對這位玩家的效果（格式同 rule_effects 的一列）：
    有隊友「這個職業近期 ≤ max_n 場」的場次勝率 vs 平時。
    每場隊友的次數：先用回補結果 counts（{場次編號: [次數...]}），沒有的再用判斷紀錄的 class_recent 對回場次。"""
    max_n = A.RULES["alt_max"] if max_n is None else max_n
    k = A.RULES["shrink_k"] if k is None else k
    if not ms:
        return None
    base = sum(1 for m in ms if m["is_winner"]) / len(ms)
    known = {}
    for no, cs in (counts or {}).items():
        if any(c is not None for c in cs):
            known[int(no)] = cs
    for e in entries:
        cs = [m.get("class_recent") for m in e.get("mates", [])]
        if all(c is None for c in cs):
            continue
        m = decision_match(e, ms)
        if m and m["record_no"] not in known and me_row(m, nick):
            known[m["record_no"]] = cs
    n = w = 0
    hit = 0
    for m in ms:
        cs = known.get(m["record_no"])
        if cs is None:
            continue
        hit += 1
        if any(c is not None and c <= max_n for c in cs):
            n += 1
            w += 1 if m["is_winner"] else 0
    wr = w / n if n else None
    diff = (wr - base) if n else 0.0
    adj = diff * n / (n + k) if n else 0.0
    verdict = "few" if n < MIN_GAMES else "effective" if adj <= A.RULES["zero_grab_remind"] else "none"
    return {"key": "alt_class", "when": "pre", "n": n, "w": w, "wr": wr, "base": base,
            "diff": diff, "adj": adj, "verdict": verdict, "known": hit}


# ---------------------------------------------------------------- 分數分段
BAND = 100            # 每段幾分
BAND_MIN_GAMES = 5    # 分段少於幾場只列出、不拿來比


def band_of(rating):
    return None if rating is None else int(rating // BAND * BAND)


def rating_bands(ms, nick):
    """依開打前分數每 BAND 分一段：[{"band", "n", "min", "avg_min", "dpm", "ccm", "d", "mate_d", "taken", "opp", "wr"}]，低分到高分。
    每分鐘的數字（dpm、ccm、taken）＝這段總量 ÷ 總分鐘（場次長短不同，長的場次佔比較重）；其餘是每場平均。"""
    by = defaultdict(list)
    for m in ms:
        p, t = me_row(m, nick), (m.get("play_time_seconds") or 0) / 60
        b = band_of(pre_rating(m, nick))
        if not p or not t or b is None:
            continue
        opp = [r for r in (_pre(q) for q in m.get("enemies", [])) if r is not None]
        by[b].append({"t": t, "dmg": p["damage_done"], "cc": p["cc_applied_count"], "d": p["death_count"],
                      "mate_d": sum(q["death_count"] for q in m["allies"] if q is not p),
                      "tk": p["damage_taken"], "opp": sum(opp) / len(opp) if opp else None,
                      "w": bool(m["is_winner"])})
    out = []
    for b in sorted(by):
        v = by[b]
        mean = lambda k: (lambda xs: sum(xs) / len(xs) if xs else None)([x[k] for x in v if x[k] is not None])
        mins = sum(x["t"] for x in v)
        per_min = lambda k: sum(x[k] for x in v) / mins
        out.append({"band": b, "n": len(v), "min": mins, "avg_min": mins / len(v),
                    "dpm": per_min("dmg"), "ccm": per_min("cc"), "d": mean("d"),
                    "mate_d": mean("mate_d"), "taken": per_min("tk"), "opp": mean("opp"), "wr": mean("w")})
    return out


def band_trend(rows, band):
    """band 這段的傷害/分 vs（1）比它低的所有場次（總傷害 ÷ 總分鐘）、（2）前一段（band − BAND）。
    回傳 {"band", "n", "dpm", "below": (分界, 平均, 比例差) 或 None, "prev": (前一段, 平均, 比例差) 或 None}；
    這段沒有資料回傳 None。"""
    cur = next((r for r in rows if r["band"] == band), None)
    if cur is None:
        return None
    low = [r for r in rows if r["band"] < band]
    n_low = sum(r["n"] for r in low)
    below = None
    if n_low >= BAND_MIN_GAMES:
        avg = sum(r["dpm"] * r["min"] for r in low) / sum(r["min"] for r in low)
        below = (band, avg, cur["dpm"] / avg - 1)
    prev = next((r for r in rows if r["band"] == band - BAND and r["n"] >= BAND_MIN_GAMES), None)
    return {"band": band, "n": cur["n"], "dpm": cur["dpm"], "below": below,
            "prev": (prev["band"], prev["dpm"], cur["dpm"] / prev["dpm"] - 1) if prev else None}
