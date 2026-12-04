"""從舊截圖建立職業圖示指紋（solare/icon_fingerprints.json）。不花 API：職業用本機場次快取標記。

用法（專案根目錄）：
  .venv\\Scripts\\python.exe -m tools.build_icon_fingerprints            # 預設用 config.json 的家門名稱
  .venv\\Scripts\\python.exe -m tools.build_icon_fingerprints --me 你的家門名稱

讀取：
  - cache/debug/*_left.png、*_right.png（overlay 讀隊伍欄時存的截圖）→ 隊伍欄圖示
  - cache/debug/*_vstrip.png（overlay 讀語音面板時存的圖示帶，位置記在 ocr.txt）→ 語音面板圖示
  - samples/*.jpg（tools/record_samples.py 錄的整張畫面）→ 隊伍欄圖示＋等待入場時的語音面板圖示
每個名字依截圖時間對上你那場的紀錄，得知他用的職業。標錯的（例如名字讀錯對到別人）用中位數排除。
只存指紋（數字），不存圖片。
"""
import argparse
import glob
import os
from collections import defaultdict
from datetime import datetime

import cv2
import numpy as np

from solare import advisor as A
from solare import detector as D
from solare import history as H
from solare import icons
from solare import session as S
from tools.player_review import default_nick

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def stamp(path):
    return datetime.strptime(os.path.basename(path)[:15], "%Y%m%d_%H%M%S")


def side_crops():
    """(時間, "left"/"right", 隊伍欄截圖)。"""
    for p in sorted(glob.glob(os.path.join(ROOT, "cache", "debug", "*_left.png"))
                    + glob.glob(os.path.join(ROOT, "cache", "debug", "*_right.png"))):
        img = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)
        yield stamp(p), ("left" if "_left" in p else "right"), img
    for p in sorted(glob.glob(os.path.join(ROOT, "samples", "*.jpg"))):
        full = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)
        for side, reg in (("left", D.SIDE_LEFT), ("right", D.SIDE_RIGHT)):
            yield stamp(p), side, D.crop(full, reg)


def debug_voice_crops():
    """(時間, 名字, 語音面板圖示)：overlay 執行時存下的圖示帶（cache/debug/*_vstrip.png）。"""
    import json
    log = os.path.join(ROOT, "cache", "debug", "ocr.txt")
    if not os.path.exists(log):
        return
    with open(log, encoding="utf-8") as f:
        lines = [ln.rstrip("\n").split("\t", 1) for ln in f if "_vstrip\t" in ln]
    for name, info in lines:
        p = os.path.join(ROOT, "cache", "debug", name + ".png")
        if not os.path.exists(p):
            continue
        g = json.loads(info)
        strip = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)
        for n, yf, xf in g["pos"]:
            yield stamp(p), n, icons.voice_icon(strip, g["sx0"], g["sx1"], yf, g["x1"] + xf * (g["x2"] - g["x1"]))


def voice_crops(my_nick):
    """(時間, 名字, 語音面板圖示)：只看等待入場的整張畫面。"""
    yield from debug_voice_crops()
    for p in sorted(glob.glob(os.path.join(ROOT, "samples", "*.jpg"))):
        full = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)
        if not D.is_waiting(D.crop(full, D.CENTER)):
            continue
        reg = D.find_names_region(full)
        if not reg:
            continue
        x1, y1, x2, y2 = reg
        sx0, sx1 = x1 + D.VOICE_STRIP_DX0, x1 + D.VOICE_STRIP_DX1
        strip = D.crop(full, (sx0, y1, sx1, y2))
        for name, yf, xf in D.read_names_pos(D.crop(full, reg), my_nick):
            yield stamp(p), name, icons.voice_icon(strip, sx0, sx1, yf, x1 + xf * (x2 - x1))


def merge_samples(old, new):
    """原本的個人樣本＋這次從截圖建的：同一個指紋只留一筆，每職業留最新的 MAX_SAMPLES 筆（截圖建的排在後面）。"""
    out = {}
    for c in set(old) | set(new):
        seen, fps = set(), []
        for fp in old.get(c, []) + new.get(c, []):
            if tuple(fp) not in seen:
                seen.add(tuple(fp))
                fps.append(fp)
        out[c] = fps[-icons.MAX_SAMPLES:]
    return out


def clean(fps):
    """去掉標錯的：跟該職業中位數不像的丟掉。"""
    arr = np.array(fps, np.float32)
    med = np.median(arr, axis=0)
    med = (med - med.mean()) / (med.std() + 1e-6)
    keep = [f for f in arr if float(np.dot(f, med)) / f.size >= 0.5]
    return keep, len(fps) - len(keep)


def main():
    ap = argparse.ArgumentParser(description="從舊截圖建立職業圖示指紋（不花 API）")
    ap.add_argument("--me", default=default_nick(), help="你的家門名稱（預設讀 config.json）")
    ap.add_argument("--region", default=None, help=f"伺服器：{'/'.join(A.REGIONS)}（預設讀 config.json，沒有就 TW）")
    a = ap.parse_args()
    if not a.me:
        raise SystemExit("請用 --me 指定你的家門名稱")
    A.set_region(a.region or A.config_region())
    matches, _ = H.cached(a.me)
    if not matches:
        raise SystemExit("本機沒有你的場次快取，請先執行一次 overlay 或 solare.advisor profile")

    found = {"side": defaultdict(list), "voice": defaultdict(list)}
    for t, side, img in side_crops():
        if img is None:
            continue
        reg = D.SIDE_LEFT if side == "left" else D.SIDE_RIGHT
        for name, y in D.read_side(img, reg):
            cls = S.label_from_matches(name, t, matches)
            icon = icons.side_icon(img, side, y, reg)
            if cls is not None and icon is not None:
                found["side"][cls].append(icons.fingerprint(icons.to_gray64(icon)))
    for t, name, icon in voice_crops(a.me):
        cls = S.label_from_matches(name, t, matches)
        if cls is not None and icon is not None:
            found["voice"][cls].append(icons.fingerprint(icons.to_gray64(icon)))

    for kind in icons.KINDS:
        samples = {}
        for cls, fps in sorted(found[kind].items()):
            keep, dropped = clean(fps)
            if keep:
                samples[str(cls)] = [np.round(f.astype(np.float64), 2).tolist() for f in keep[-icons.MAX_SAMPLES:]]
            print(f"  {kind:<5} {A.CLASS_NAMES.get(cls, cls):<6} {len(keep):>4} 筆" + (f"（排除 {dropped} 筆標錯）" if dropped else ""))
        if samples:
            samples = merge_samples(icons._load_samples(kind), samples)   # 保留原本的個人樣本（含賽後、提前離場學到的）
            icons.save_samples(kind, samples)          # 個人樣本（cache/icons/）
            icons.export_base(kind, samples)           # 附在專案的基本指紋（solare/icon_fingerprints.json）
        print(f"{kind}：{len(samples)} 個職業")
    print("已寫入", os.path.relpath(icons.DB_PATH, ROOT))


if __name__ == "__main__":
    main()
