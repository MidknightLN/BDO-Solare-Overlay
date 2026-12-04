"""回補「隊友練角」的個人紀錄：抓你過去每場隊友的對戰紀錄，算出那場他這個職業在前 20 場玩了幾場。

用法（專案根目錄）：
  .venv\\Scripts\\python.exe -m tools.backfill_alt                 # 預設用 config.json 的家門名稱
  .venv\\Scripts\\python.exe -m tools.backfill_alt --max 1000      # 本次最多幾次請求

- 每位隊友只抓到涵蓋「跟你同場最早那場＋再往前 20 場」為止；大數據快取裡已經夠用的不重抓
- 抓到的紀錄存 cache/alt_backfill_<伺服器>/（只留場次編號與他的職業），中斷後下次接著抓
- 結果存 cache/alt_counts_<伺服器>_<家門名稱>.json：{場次編號: [隊友1 次數, 隊友2 次數]}（次數 None＝資料不足）
  對戰分析「規則效果」的個人練角會一起用；可以中斷，下次接著抓
- 跟進場查詢共用限速（每分鐘 BULK_PER_MIN 次）；今日剩餘低於 BULK_DAILY_RESERVE 就停
"""
import argparse
import os
import urllib.parse

from solare import advisor as A
from solare import analysis as AN
from solare import bulk as B
from solare import history as H
from tools.player_review import default_nick

WINDOW = 20      # 跟即時提醒相同：前 20 場（不分積分／練習）


def class_count(nick, ms, record_no):
    """record_no 那場他用的職業，在他前 WINDOW 場出現幾次；找不到那場、或前面少於 alt_min_recent 場回傳 None。"""
    rows = []
    for m in sorted(ms, key=lambda m: m["record_no"]):
        me = next((p for p in m.get("allies", []) if p["user_nickname"] == nick), None)
        if me:
            rows.append((m["record_no"], me["class_type"]))
    idx = next((i for i, (no, _) in enumerate(rows) if no == record_no), None)
    if idx is None:
        return None
    before = rows[max(0, idx - WINDOW):idx]
    if len(before) < A.RULES["alt_min_recent"]:
        return None
    return sum(1 for _, c in before if c == rows[idx][1])


def saved_path(nick):
    return os.path.join(A.CACHE_DIR, f"alt_backfill_{A.REGION}", B._safe(nick) + ".json")


def load_saved(nick):
    """之前回補抓過的紀錄（中斷後接著抓用）；沒抓過回傳 None。"""
    import json
    try:
        with open(saved_path(nick), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save(nick, ms):
    """只存算次數用得到的欄位（場次編號、本人職業），不存其他玩家資料。"""
    os.makedirs(os.path.dirname(saved_path(nick)), exist_ok=True)
    slim = [{"record_no": m["record_no"],
             "allies": [{"user_nickname": nick, "class_type": p["class_type"]}
                        for p in m.get("allies", []) if p["user_nickname"] == nick]} for m in ms]
    A.write_json(saved_path(nick), slim)


def covers(nick, ms, oldest):
    """這份紀錄有沒有涵蓋 oldest 那場，而且前面還有 WINDOW 場。"""
    nos = sorted(m["record_no"] for m in ms)
    return oldest in nos and nos.index(oldest) >= WINDOW


def fetch_until(f, nick, oldest):
    """從最新往前抓，直到涵蓋 oldest 那場再往前 WINDOW 場，或沒有更多。"""
    out, page = [], 1
    while True:
        d = f._get(f"/players/{A.REGION}/{urllib.parse.quote(nick)}", {"limit": 50, "page": page})
        ms = d.get("matches", [])
        out += ms
        older = sum(1 for m in out if m["record_no"] < oldest)
        if not ms or not d.get("pagination", {}).get("has_more") or older >= WINDOW:
            return out
        page += 1


def main():
    ap = argparse.ArgumentParser(description="回補隊友練角的個人紀錄（花 API）")
    ap.add_argument("--me", default=default_nick(), help="你的家門名稱（預設讀 config.json）")
    ap.add_argument("--region", default=None, help=f"伺服器：{'/'.join(A.REGIONS)}（預設讀 config.json，沒有就 TW）")
    ap.add_argument("--max", type=int, default=1500, help="本次最多幾次請求")
    a = ap.parse_args()
    if not a.me:
        raise SystemExit("請用 --me 指定你的家門名稱")
    A.set_region(a.region or A.config_region())
    mine, _ = H.cached(a.me)
    if not mine:
        raise SystemExit("本機沒有你的場次快取，請先執行一次 overlay")
    counts = AN.load_alt_counts(a.me)
    todo = {}                                    # 隊友 → 跟你同場最早那場
    for m in mine:
        if str(m["record_no"]) in counts:
            continue
        for p in m.get("allies", []):
            n = p["user_nickname"]
            if n != a.me:
                todo[n] = min(todo.get(n, m["record_no"]), m["record_no"])
    print(f"要算的場次 {sum(1 for m in mine if str(m['record_no']) not in counts)}，隊友 {len(todo)} 位")

    f = B.Fetcher(max_requests=a.max)
    hist, skipped, failed, reason = {}, 0, 0, "done"
    try:
        for i, (nick, oldest) in enumerate(sorted(todo.items())):
            ms = load_saved(nick)
            if ms is None:
                ms = B.load_player(nick) if os.path.exists(B.player_path(nick)) else []
                if not covers(nick, ms, oldest):
                    try:
                        ms = fetch_until(f, nick, oldest)
                    except A.AdvisorError as e:
                        if getattr(e, "code", None) != 404:   # 連線問題：不存，下次重抓
                            failed += 1
                            continue
                        ms, skipped = [], skipped + 1     # 改名、查無此人
                save(nick, ms)
            hist[nick] = ms
            if (i + 1) % 20 == 0:
                print(f"  {i + 1}/{len(todo)} 位，請求 {f.requests} 次，今日剩餘 {A._stats.get('daily_remaining')}")
    except B.Cancelled as e:
        reason = str(e) or "cancel"

    done = 0
    for m in mine:
        key = str(m["record_no"])
        others = [p["user_nickname"] for p in m.get("allies", []) if p["user_nickname"] != a.me]
        if key in counts or not all(n in hist for n in others):
            continue                              # 隊友還沒抓完的場次下次再算
        counts[key] = [class_count(n, hist[n], m["record_no"]) for n in others]
        done += 1
    A.write_json(AN.alt_counts_path(a.me), counts)
    print(f"結束（{reason}）：請求 {f.requests} 次，新算 {done} 場，共 {len(counts)} 場，查無此人 {skipped} 位，連線失敗 {failed} 位（下次重抓）")
    print("已寫入", os.path.relpath(AN.alt_counts_path(a.me), os.path.dirname(A.CACHE_DIR)))

    ranked = [m for m in mine if H.is_ranked(m)]
    for k in A.ALT_MAX_RANGE:
        r = AN.alt_effect(ranked, a.me, AN.read_decisions(), max_n=k, counts=counts)
        big = A.alt_big(k)
        print(f"  門檻 ≤{k}：你 {r['n']} 場 勝率 {r['wr'] or 0:.0%}（平時 {r['base']:.0%}，差 {r['diff']:+.1%}，調整後 {r['adj']:+.1%}）"
              + (f"｜大數據 {big['n']} 場 {big['diff']:+.1%}" if big else ""))


if __name__ == "__main__":
    main()
