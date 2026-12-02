"""判斷紀錄分析（規格第 8 節）。資料來源：Down Attack。

用法（專案根目錄）：
  .venv\\Scripts\\python.exe -m tools.review_decisions 你的家門名稱            # 統計＋對回結果＋回測
  .venv\\Scripts\\python.exe -m tools.review_decisions 你的家門名稱 --pages 12 # 回測用幾頁（每頁 50 場，預設全季）

三部分：
  1. 紀錄統計：overlay 記下的每場判斷，退了幾場、打了幾場，依「有沒有提醒 × 實際」分組
  2. 對回結果：打了的場次用「時間＋隊友名字」對上你的對戰紀錄，補上勝負與加減分
     （結果存 cache/decision_results.json，不改原始紀錄）
  3. 回測：拿你過去打完的場次套同一套規則，看「會有提醒」的場次實際輸贏多少分
     ＝ 估算有提醒時退出能省多少分
限制：
  - API 只有打完的場次，退掉的場次無法得知「如果打了會怎樣」，只能用回測估算
  - 回測不含「隊友近 20 場勝率」規則（拿不到當時的近期勝率）
"""
import argparse
import json
import os
from collections import defaultdict
from datetime import datetime, timedelta

from solare import advisor as A
from solare.session import LOG_PATH, similar

RESULTS_PATH = os.path.join(A.CACHE_DIR, "decision_results.json")


# ---------------------------------------------------------------- 資料
DUP_WINDOW = timedelta(minutes=15)


def _mates(r):
    return [m["nick"] for m in r.get("mates", []) if m.get("nick") not in (None, "?")]


def _same_mates(a, b):
    """兩筆紀錄的隊友是否相同（容許 OCR 錯一個字，例：天乙丙丁 / 天甲丙丁）。"""
    ma, mb = _mates(a), _mates(b)
    return bool(ma) and len(ma) == len(mb) and all(any(similar(x, y) for y in mb) for x in ma)


def load_log():
    """讀判斷紀錄（略過查詢統計、相性重算等非判斷紀錄），並去掉重複紀錄：
    跟上一筆隊友完全相同且相隔 15 分鐘內 → 同一個等待室被重複記錄（2026-11-30 以前的版本會發生）。"""
    if not os.path.exists(LOG_PATH):
        return []
    with open(LOG_PATH, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    rows = [r for r in rows if not r.get("type")]
    out = []
    for r in rows:
        if out and _same_mates(r, out[-1]):
            gap = datetime.strptime(r["time"], "%Y-%m-%d %H:%M:%S") - \
                datetime.strptime(out[-1]["time"], "%Y-%m-%d %H:%M:%S")
            if gap <= DUP_WINDOW:
                if out[-1].get("outcome") != "打" and r.get("outcome") == "打":
                    out[-1] = r            # 同一場：以「打」為準（真的有開打）
                continue
        out.append(r)
    return out


def load_results():
    try:
        with open(RESULTS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def fetch_my_matches(nick, pages):
    """自己的場次（新到舊）；用本機快取，只抓新場次。每場的 allies／enemies 有當時分數。"""
    from solare import history
    return history.update(nick, pages * 50)[0]


def local_time(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().replace(tzinfo=None)


def me_in(m, nick):
    return next((p for p in m.get("allies", []) if p["user_nickname"] == nick), None)


def rating_is_after(matches, nick):
    """判斷 rank_rating 是賽後還是賽前：連續兩場 r[新] == r[舊] + 加減分 → 賽後。"""
    after = before = 0
    for new, old in zip(matches, matches[1:]):
        a, b = me_in(new, nick), me_in(old, nick)
        if not (a and b) or a.get("vary_rank_rating") is None:
            continue
        if a["rank_rating"] == b["rank_rating"] + a["vary_rank_rating"]:
            after += 1
        elif a["rank_rating"] + a["vary_rank_rating"] == b["rank_rating"] + (b.get("vary_rank_rating") or 0):
            before += 1
    return after >= before


# ---------------------------------------------------------------- 1. 紀錄統計
def section_log(log):
    print("=" * 60)
    print("1. 判斷紀錄統計（overlay 實際記下的場次）")
    if not log:
        print("   還沒有紀錄（overlay 實際使用後才會累積到 cache/decisions.jsonl）")
        return
    played = sum(1 for r in log if r.get("outcome") == "打")
    left = sum(1 for r in log if r.get("outcome") == "退")
    print(f"   共 {len(log)} 場判斷：打 {played} 場、**退 {left} 場**")
    table = defaultdict(int)
    for r in log:
        table[(r.get("verdict"), r.get("outcome"))] += 1
    name = {"打": "沒提醒", "退出": "有提醒", None: "資料不足"}
    for v in ("打", "退出", None):
        cells = [f"實際{o} {table[(v, o)]}" for o in ("打", "退")]
        if any(table[(v, o)] for o in ("打", "退")):
            print(f"   {name[v]:　<4}：" + "、".join(cells))


# ---------------------------------------------------------------- 2. 對回結果
def section_backfill(log, matches, nick, results):
    print("=" * 60)
    print("2. 打了的場次對回結果")
    pending = [r for r in log if r.get("outcome") == "打" and r["time"] not in results]
    for r in pending:
        t = datetime.strptime(r["time"], "%Y-%m-%d %H:%M:%S")
        mates = [m["nick"] for m in r.get("mates", []) if m.get("nick") not in (None, "?")]
        for m in matches:
            mt = local_time(m["match_date"])
            if not (t - timedelta(minutes=5) <= mt <= t + timedelta(minutes=25)):
                continue
            names = [p["user_nickname"] for p in m.get("allies", [])]
            if mates and not all(any(similar(x, n) for n in names) for x in mates):
                continue
            me = me_in(m, nick)
            results[r["time"]] = {"record_no": m["record_no"], "is_winner": m["is_winner"],
                                  "vary": me.get("vary_rank_rating") if me else None}
            break
    if pending:
        with open(RESULTS_PATH, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=1)
    rows = [(r, results.get(r["time"])) for r in log if r.get("outcome") == "打"]
    if not rows:
        print("   沒有打了的場次紀錄")
        return
    matched = [(r, x) for r, x in rows if x]
    print(f"   打了 {len(rows)} 場，對到結果 {len(matched)} 場"
          + (f"（{len(rows) - len(matched)} 場還沒在 API 出現或對不到）" if len(matched) < len(rows) else ""))
    for v, label in (("打", "沒提醒"), ("退出", "有提醒")):
        sub = [x for r, x in matched if r.get("verdict") == v]
        if sub:
            w = sum(1 for x in sub if x["is_winner"])
            pts = sum(x["vary"] or 0 for x in sub)
            print(f"   {label}：{len(sub)} 場 {w} 勝 {len(sub) - w} 敗（{w / len(sub):.0%}），分數 {pts:+d}")


# ---------------------------------------------------------------- 3. 回測
def section_backtest(matches, nick, profile, min_rating):
    print("=" * 60)
    print("3. 回測：過去的場次套用目前規則（不含隊友近期勝率規則）")
    after = rating_is_after(matches, nick)
    stats = defaultdict(lambda: [0, 0, 0])   # 建議 → [場數, 勝, 分數]
    reasons = defaultdict(lambda: [0, 0, 0])
    for m in matches:
        me = me_in(m, nick)
        if not me or me.get("vary_rank_rating") is None:
            continue
        vary = me["vary_rank_rating"]
        my_r = me["rank_rating"] - vary if after else me["rank_rating"]   # 換成賽前分數
        if min_rating and my_r < min_rating:
            continue
        mates, ratings = [], []
        for p in m["allies"]:
            if p is me:
                continue
            mates.append({"nick": p["user_nickname"], "class": p["class_type"], "branch": p["skill_branch_type"],
                          "recent_wr": None, "recent_n": 0})
            r = p.get("rank_rating")
            if r is not None and after and p.get("vary_rank_rating") is not None:
                r -= p["vary_rank_rating"]
            ratings.append(r)
        prof = dict(profile, my_class=[me["class_type"], me["skill_branch_type"]])
        verdict, log = A.decide(prof, my_r, mates, ratings)
        s = stats[verdict]
        s[0] += 1
        s[1] += int(bool(m["is_winner"]))
        s[2] += vary
        if verdict == "退出":
            tag = getattr(log[0], "tag", None)
            key = {"zero_grab": "0 抓", "rating_gap": "分差"}.get(tag, "總分")
            rs = reasons[key]
            rs[0] += 1
            rs[1] += int(bool(m["is_winner"]))
            rs[2] += vary
    total = sum(s[0] for s in stats.values())
    print(f"   場數 {total}" + (f"（賽前分數 ≥ {min_rating}）" if min_rating else "")
          + f"；rank_rating 判定為{'賽後' if after else '賽前'}分數")
    for v, label in (("打", "不會提醒"), ("退出", "會提醒")):
        n, w, pts = stats[v]
        if n:
            print(f"   {label}：{n} 場 {w} 勝 {n - w} 敗（{w / n:.0%}），分數 {pts:+d}")
    for k, (n, w, pts) in sorted(reasons.items(), key=lambda x: -x[1][0]):
        print(f"     └ {k}：{n} 場（{w / n:.0%}），分數 {pts:+d}")
    n, w, pts = stats["退出"]
    if n:
        print(f"   → 有提醒的這 {n} 場若都退出，估計少掉 {-pts:+d} 分"
              f"（對手資訊出現前退出不扣分）")


def main():
    ap = argparse.ArgumentParser(description="判斷紀錄分析（資料來源：Down Attack）")
    ap.add_argument("nick")
    ap.add_argument("--pages", type=int, default=12, help="回測抓幾頁自己的場次（每頁 50）")
    ap.add_argument("--min-rating", type=int, default=1350, help="回測只看賽前分數 ≥ 此值的場次")
    ap.add_argument("--region", default=None, help=f"伺服器：{'/'.join(A.REGIONS)}（預設讀 config.json，沒有就 TW）")
    a = ap.parse_args()
    A.set_region(a.region or A.config_region())
    for w in A.apply_settings(A.read_config()):     # 自訂的門檻也套用到回測
        print("[設定]", w)

    log = load_log()
    section_log(log)
    matches = fetch_my_matches(a.nick, a.pages)
    section_backfill(log, matches, a.nick, load_results())
    section_backtest(matches, a.nick, A.load_profile(a.nick), a.min_rating)
    s = A.take_stats()
    print("=" * 60)
    print(f"本次查詢 {s['requests']} 次" + (f"，今日剩 {s['daily_remaining']} 次" if s["daily_remaining"] else ""))
    print("資料來源：Down Attack")


if __name__ == "__main__":
    try:
        main()
    except A.AdvisorError as e:
        raise SystemExit(str(e))
