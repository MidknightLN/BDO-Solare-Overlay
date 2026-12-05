"""建立職業對職業相性表（開發用；結果附在程式裡發佈，使用者不用自己下載）。

用法（專案根目錄）：
  .venv\\Scripts\\python.exe -m tools.build_class_matrix              # 抓取（可中斷、接續）＋計算
  .venv\\Scripts\\python.exe -m tools.build_class_matrix --no-fetch   # 只用已抓的資料重算
  .venv\\Scripts\\python.exe -m tools.build_class_matrix --update     # 已抓的玩家各補最新 50 場再重算

1. 抓各職業（覺醒、繼承分開）排行前 N 名、每人 M 場；場數不夠往排行後面抓（solare/bulk.py）
   原始資料在 cache/bulk_<伺服器>/（其他玩家的資料，只在本機）
2. 算出：
   - solare/class_matrix_<伺服器>.json：每個職業＋分支跟各職業同隊／對戰時的勝率差與場數（只有統計數字，可上傳）
   - cache/bulk_<伺服器>/report.md、report.csv：各職業的規則通用性報告（參考用）
"""
import argparse
import json
import os
import time

from solare import advisor as A
from solare import backtest as BT
from solare import bulk as B

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def matrix_path(region=None):
    return os.path.join(ROOT, "solare", f"class_matrix_{region or A.REGION}.json")


def main():
    ap = argparse.ArgumentParser(description="建立職業對職業相性表")
    ap.add_argument("--region", default=None)
    ap.add_argument("--players", type=int, default=10, help="每組（職業＋分支）前幾名")
    ap.add_argument("--games", type=int, default=200, help="每人幾場")
    ap.add_argument("--max-requests", type=int, default=3000, help="這次最多送幾次請求")
    ap.add_argument("--no-fetch", action="store_true", help="不抓，只用已抓的資料計算")
    ap.add_argument("--update", action="store_true", help="已抓的玩家各重抓最新一頁（50 場）合併後重算")
    ap.add_argument("--tag", default=time.strftime("%Y-%m-%d"), help="更新標記：同一個標記中斷後接續時已更新的人跳過")
    ap.add_argument("--per-min", type=int, default=B.BULK_PER_MIN, help="每分鐘最多幾次請求（索拉雷沒開放的時段可調高）")
    ap.add_argument("--reserve", type=int, default=B.BULK_DAILY_RESERVE,
                    help="今日額度剩這麼多就停（留給排位查詢；索拉雷沒開放的時段可設 0 用完）")
    a = ap.parse_args()
    B.BULK_DAILY_RESERVE = a.reserve
    B.BULK_PER_MIN = a.per_min
    A.set_region(a.region or A.config_region())
    A.set_deadline(None)
    if not a.no_fetch:
        last = [0.0]

        def progress(d):
            if time.time() - last[0] >= 30 or d.get("state") == "done":
                last[0] = time.time()
                print(time.strftime("%H:%M:%S"), d.get("state"), d.get("key", ""), d.get("have", ""),
                      d.get("step", ""), d.get("steps", ""),
                      "請求", d.get("requests"), "今日剩", A._stats.get("daily_remaining"), flush=True)
        f = B.Fetcher(a.players, a.games, a.max_requests, progress=progress)
        r = B.update_players(f, a.tag) if a.update else f.run()
        print("抓取結束：", r, flush=True)
    res = BT.analyze()
    md, cs = BT.write_reports(res)
    m = BT.class_matrix(res, season=(B.load_plan() or {}).get("season"), players=B.load_players())
    A.write_json(matrix_path(), m, indent=0)
    print(f"相性表：{matrix_path()}（{len(m['mates'])} 組）\n報告：{md}\n      {cs}")


if __name__ == "__main__":
    main()
