"""分析某位隊友：你跟他同隊的所有場次（贏／輸時他和你的表現），以及他自己近期的平均。資料來源：Down Attack。

用法（專案根目錄）：
  .venv\\Scripts\\python.exe -m tools.player_review 隊友名字            # 預設用 config.json 的家門名稱
  .venv\\Scripts\\python.exe -m tools.player_review 隊友名字 --me 你的家門名稱

查詢次數：你的場次用本機快取（只抓新場次，通常 1 次）＋ 他的近 20 場（1 次），共約 2 次。
用途：判斷某人是「真的雷」還是「剛好那場失常」，決定要不要加進黑名單。
"""
import argparse
import json
import os

from solare import advisor as A
from solare import history as H
from tools.review_decisions import local_time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def default_nick():
    try:
        with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
            return json.load(f).get("my_nick")
    except (OSError, ValueError):
        return None


def line(p):
    return (f"{A.class_label(p['class_type'], p['skill_branch_type'])} 分數{p.get('rank_rating')}"
            f" 殺{p['kill_count']} 死{p['death_count']} 控{p['cc_applied_count']}"
            f" 傷{p['damage_done'] // 1000}k 受{p['damage_taken'] // 1000}k")


def main():
    ap = argparse.ArgumentParser(description="分析某位隊友（資料來源：Down Attack）")
    ap.add_argument("target", help="隊友名字")
    ap.add_argument("--me", default=default_nick(), help="你的家門名稱（預設讀 config.json）")
    ap.add_argument("--detail", type=int, default=2, help="列出最近幾場的完整雙方數據")
    ap.add_argument("--region", default=None, help=f"伺服器：{'/'.join(A.REGIONS)}（預設讀 config.json，沒有就 TW）")
    a = ap.parse_args()
    A.set_region(a.region or A.config_region())
    if not a.me:
        raise SystemExit("請用 --me 指定你的家門名稱")

    ms, _ = H.update(a.me, 600)
    rows = []
    for m in ms:
        him = next((p for p in m["allies"] if p["user_nickname"].lower() == a.target.lower()), None)
        if him:
            rows.append((m, him, next(p for p in m["allies"] if p["user_nickname"] == a.me)))

    if not rows:
        print(f"本季快取裡你沒有跟 {a.target} 同隊過（剛打完的場次 API 可能要晚一點才出現）")
    else:
        print(f"== 你跟 {a.target} 同隊的最近 {min(a.detail, len(rows))} 場（完整數據）")
        for m, _, _ in rows[:a.detail]:
            print(f"-- {local_time(m['match_date']):%m-%d %H:%M} {'勝' if m['is_winner'] else '敗'} 回合勝方 {m.get('win_record')}")
            for side in ("allies", "enemies"):
                for p in m[side]:
                    mark = " ◀" if p["user_nickname"].lower() == a.target.lower() else ""
                    print(f"   {'我方' if side == 'allies' else '敵方'} {p['user_nickname']:<10} {line(p)}{mark}")

        print(f"\n== 所有同隊場次（{len(rows)} 場）")
        for m, h, me in rows:
            print(f"  {local_time(m['match_date']):%m-%d %H:%M} {'勝' if m['is_winner'] else '敗'} {me.get('vary_rank_rating') or 0:+d}"
                  f" | {a.target} 殺{h['kill_count']} 死{h['death_count']} 傷{h['damage_done'] // 1000}k"
                  f" | 你 殺{me['kill_count']} 死{me['death_count']} 傷{me['damage_done'] // 1000}k")
        w = sum(1 for m, _, _ in rows if m["is_winner"])
        pts = sum(me.get("vary_rank_rating") or 0 for _, _, me in rows)
        print(f"  合計：{w} 勝 {len(rows) - w} 敗，分數 {pts:+d}")
        for label, sel in (("贏的場", True), ("輸的場", False)):
            sub = [(h, me) for m, h, me in rows if bool(m["is_winner"]) == sel]
            if sub:
                n = len(sub)
                print(f"  {label} {n} 場：{a.target} 平均 殺{sum(h['kill_count'] for h, _ in sub) / n:.1f}"
                      f" 死{sum(h['death_count'] for h, _ in sub) / n:.1f} 傷{sum(h['damage_done'] for h, _ in sub) / n / 1000:.0f}k"
                      f"／你 傷{sum(me['damage_done'] for _, me in sub) / n / 1000:.0f}k")

    d = A.fetch_player(a.target, 20)
    if d is None:
        print(f"\n查無此人：{a.target}")
    else:
        nick = d["user_nickname"]
        own = [next(p for p in x["allies"] if p["user_nickname"] == nick) for x in d["matches"]]
        n = len(own) or 1
        wins = sum(1 for x in d["matches"] if x["is_winner"])
        print(f"\n== {nick} 自己近 {len(own)} 場：{wins} 勝（{wins / n:.0%}），平均 殺{sum(p['kill_count'] for p in own) / n:.1f}"
              f" 死{sum(p['death_count'] for p in own) / n:.1f} 傷{sum(p['damage_done'] for p in own) / n / 1000:.0f}k")
        print(f"   整季 {d['overall']['total_games']} 場 勝率 {d['overall']['winrate']}%，目前分數 {d['rank_rating']}")
    s = A.take_stats()
    print(f"\n本次查詢 {s['requests']} 次" + (f"，今日剩 {s['daily_remaining']} 次" if s["daily_remaining"] else ""))
    print("資料來源：Down Attack")


if __name__ == "__main__":
    try:
        main()
    except A.AdvisorError as e:
        raise SystemExit(str(e))
