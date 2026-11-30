"""錄樣本：打索拉雷時定期截黑色沙漠畫面，用來決定自動偵測要看哪個區域、比對哪些文字。

用法（專案根目錄）：
  .venv\\Scripts\\python.exe -m tools.record_samples
  打 1～2 場索拉雷（含排隊、進場等待、開打、結算），結束按 Ctrl+C。

省資源設計：
  - 每 INTERVAL 秒截一次；遊戲不在前景、最小化或沒開時只睡覺（切去別的視窗就不會錄）
  - 畫面跟上一張幾乎一樣就不存（縮圖比對），避免存一堆重複圖
"""
import os
import time
from datetime import datetime

import cv2
import numpy as np

from solare.capture import find_bdo_window, is_usable, is_window_alive, screenshot

INTERVAL = 2.0          # 秒
DIFF_THRESHOLD = 4.0    # 縮圖平均差異低於此值視為同一畫面
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples")


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    print(f"樣本存到 {OUT_DIR}，Ctrl+C 結束")
    prev_thumb, saved, hwnd = None, 0, None
    try:
        while True:
            time.sleep(INTERVAL)
            if not is_window_alive(hwnd):
                hwnd = find_bdo_window()   # 遊戲重開或尚未開才重找
            if not is_usable(hwnd):        # 不在前景 / 最小化 → 不截
                continue
            try:
                img = screenshot(hwnd)
            except Exception as e:  # 視窗剛關閉等情況，下一輪重找
                print("截圖失敗：", e)
                hwnd = None
                continue
            thumb = cv2.resize(img, (160, 90), interpolation=cv2.INTER_AREA).astype(np.int16)
            if prev_thumb is not None and np.abs(thumb - prev_thumb).mean() < DIFF_THRESHOLD:
                continue
            prev_thumb = thumb
            name = datetime.now().strftime("%Y%m%d_%H%M%S") + ".jpg"
            cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tofile(os.path.join(OUT_DIR, name))
            saved += 1
            print(f"\r已存 {saved} 張（{img.shape[1]}x{img.shape[0]}）", end="")
    except KeyboardInterrupt:
        print(f"\n結束，共 {saved} 張")


if __name__ == "__main__":
    main()
