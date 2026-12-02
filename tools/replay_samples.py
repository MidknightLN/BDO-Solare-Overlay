"""用錄好的樣本重播偵測流程（與實際偵測共用 MatchTracker），檢查事件與耗時。

用法（專案根目錄）：
  .venv\\Scripts\\python.exe -m tools.replay_samples 你的家門名稱
"""
import glob
import os
import sys
import time
from collections import Counter
from datetime import datetime

import cv2
import numpy as np

from solare import detector as d

SAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples")


def main():
    tracker = d.MatchTracker(sys.argv[1] if len(sys.argv) > 1 else "")
    grabs, total = Counter(), 0.0
    prefix = sys.argv[2] if len(sys.argv) > 2 else ""      # 只重播某天／某時段，例如 20261201
    files = sorted(glob.glob(os.path.join(SAMPLES, prefix + "*.jpg")))
    now = [0.0]
    tracker.clock = lambda: now[0]      # 用樣本檔名的拍攝時間當時鐘（離場判斷看秒數）
    for f in files:
        img = cv2.imdecode(np.fromfile(f, np.uint8), 1)
        now[0] = datetime.strptime(os.path.basename(f)[:15], "%Y%m%d_%H%M%S").timestamp()
        tracker.set_screen(img.shape[1], img.shape[0])

        def grab(region):
            grabs["full" if region is None else region] += 1
            return img if region is None else d.crop(img, region)

        t = time.perf_counter()
        events = tracker.tick(grab)
        total += time.perf_counter() - t
        for e in events:
            print(os.path.basename(f)[:15], tracker.state, f"縮放{tracker.layout.s:.2f}", e[:1] if e[0] == "sides" else e,
                  f"（競技場伺服器：{tracker.arena_server}）" if e[0] in ("left", "started") else "")
    print(f"[總計] {len(files)} 張，偵測總耗時 {total * 1000:.0f} ms，平均 {total * 1000 / len(files):.1f} ms/張")
    names = {d.BARS: "紅藍條", d.CENTER: "中上文字", "full": "面板(整張)"}
    print("[取圖次數]", {names.get(k, k): v for k, v in grabs.items()})


if __name__ == "__main__":
    main()
