"""職業圖示辨識：比對名字旁的職業圖示，判斷這場玩的職業（不分覺醒／繼承，兩者圖示相同）。

不存圖片，只存「指紋」：圖示中央圖騰的邊緣強度縮成 12x12 的數字。
灰階邊緣特徵不受敵我顏色影響；比對時在 ±4 像素內平移，容許截圖位置偏差。
兩種圖示外觀不同，各自一套：
  side  = 開打後左右隊伍欄的菱形圖示
  voice = 進場等待時語音面板名字左邊的小圖示
兩個來源合併使用（同一職業以個人的為準）：
  solare/icon_fingerprints.json  附在專案的基本指紋，只由 tools/build_icon_fingerprints.py 寫入
  cache/icons/samples_*.json     個人樣本，每場結束自動補充（learn），每職業最多 MAX_SAMPLES 筆
"""
import json
import os

import cv2
import numpy as np

from solare import advisor as A

FP_N = 12                  # 指紋邊長
# 最像的職業至少要這麼像、且要比第二像的高出這麼多。
# 依時段分開驗證（2026-12-01）：沒有樣板的職業最高只到 0.72，這個門檻下不會被認成別的職業，正確的保留 99%
# 語音面板：實戰諾娃圖示 0.82（領先 0.25）被擋掉 → 分數門檻放寬、領先門檻提高
MIN_SCORE = {"side": 0.85, "voice": 0.80}
MIN_MARGIN = {"side": 0.12, "voice": 0.15}
MAX_SAMPLES = 40           # 每職業保留幾筆樣本（取中位數當樣板）
# 長得像的職業圖示（巫師↔女巫）：對方也要有樣板、且領先至少 LOOKALIKE_MARGIN 才採用，否則交給近期紀錄判斷
LOOKALIKE = {28: 31, 31: 28}
LOOKALIKE_MARGIN = 0.20
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon_fingerprints.json")
KINDS = ("side", "voice")

_db = None


def _samples_path(kind):
    return os.path.join(A.CACHE_DIR, "icons", f"samples_{kind}.json")


def to_gray64(bgr):
    return cv2.cvtColor(cv2.resize(bgr, (64, 64), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)


def fingerprint(gray64, dx=0, dy=0):
    """64x64 灰階圖示 → 指紋：中央 30x30（可平移）的梯度強度，縮成 12x12 後標準化。"""
    c = gray64[17 + dy:47 + dy, 17 + dx:47 + dx].astype(np.float32)
    gx, gy = cv2.Sobel(c, cv2.CV_32F, 1, 0), cv2.Sobel(c, cv2.CV_32F, 0, 1)
    v = cv2.resize(cv2.magnitude(gx, gy), (FP_N, FP_N), interpolation=cv2.INTER_AREA).ravel()
    return (v - v.mean()) / (v.std() + 1e-6)


def _norm(v):
    v = np.asarray(v, np.float32)
    return (v - v.mean()) / (v.std() + 1e-6)


def _median(fps):
    return _norm(np.median(np.array(fps, np.float32), axis=0))


def load_db():
    """{"side": {職業代碼字串: 指紋}, "voice": {...}}：基本指紋＋個人樣本（個人的優先）；讀一次後快取。"""
    global _db
    if _db is None:
        try:
            with open(DB_PATH, encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError):
            raw = {}
        _db = {k: {c: _norm(v) for c, v in raw.get(k, {}).items()} for k in KINDS}
        for k in KINDS:
            for c, fps in _load_samples(k).items():
                if fps:
                    _db[k][c] = _median(fps)
    return _db


def scores(bgr, kind):
    """圖示 → [(分數, 職業代碼)] 由高到低；分數 = 指紋相關係數（-1～1）。"""
    temps = load_db()[kind]
    if not temps or bgr is None or bgr.size == 0:
        return []
    g = to_gray64(bgr)
    fps = [fingerprint(g, dx, dy) for dx in range(-4, 5, 2) for dy in range(-4, 5, 2)]
    out = [(max(float(np.dot(f, t)) / t.size for f in fps), int(c)) for c, t in temps.items()]
    return sorted(out, reverse=True)


def classify(bgr, kind):
    """圖示 → 職業代碼；不夠像或跟第二名分不開時回傳 None（交給近期紀錄判斷）。"""
    sc = scores(bgr, kind)
    if not sc or sc[0][0] < MIN_SCORE[kind]:
        return None
    if len(sc) > 1 and sc[0][0] - sc[1][0] < MIN_MARGIN[kind]:
        return None
    top = sc[0][1]
    if top in LOOKALIKE:
        other = next((s for s, c in sc if c == LOOKALIKE[top]), None)
        if other is None or sc[0][0] - other < LOOKALIKE_MARGIN:
            return None
    return top


def vote(icons, kind):
    """同一個人多張截圖的圖示 → 多數決的職業（都認不出來回傳 None）。"""
    from collections import Counter
    c = Counter(x for x in (classify(i, kind) for i in icons) if x is not None)
    return c.most_common(1)[0][0] if c else None


# ---------------------------------------------------------------- 切圖示
def side_icon(side_img, side, y, region):
    """隊伍欄截圖中，中心在 y（畫面比例）那一列的菱形圖示。side = "left"/"right"。"""
    h, w = side_img.shape[:2]
    yc = int((y - region[1]) / (region[3] - region[1]) * h)
    s = int(0.20 * w)
    xc = int(0.10 * w) if side == "left" else int(0.90 * w)
    icon = side_img[max(0, yc - s // 2): yc + s // 2, max(0, xc - s // 2): xc + s // 2]
    return icon if icon.shape[0] >= s * 0.8 and icon.shape[1] >= s * 0.8 else None


VOICE_SIZE, VOICE_GAP = 0.0140, 0.0015   # 2560 寬、介面 100% 時的圖示邊長、圖示右緣到名字的距離（畫面寬度比例）


def voice_icon(strip_img, sx0, sx1, y_frac, text_x, size=VOICE_SIZE, gap=VOICE_GAP):
    """語音面板圖示帶（畫面比例 x 從 sx0 到 sx1）中，名字文字起點在 text_x、中心高度 y_frac 那一行左邊的圖示。
    size、gap 依介面縮放比例（layout.voice_icon）。"""
    h, w = strip_img.shape[:2]
    px = w / (sx1 - sx0)                        # 每單位畫面比例是幾個像素
    s = int(size * px)
    right = int((text_x - gap - sx0) * px)
    yc = int(y_frac * h)
    icon = strip_img[max(0, yc - s // 2): yc + s // 2, max(0, right - s): max(0, right)]
    return icon if icon.shape[0] >= s * 0.8 and icon.shape[1] >= s * 0.8 else None


# ---------------------------------------------------------------- 學習
def _load_samples(kind):
    try:
        with open(_samples_path(kind), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def learn(kind, labeled):
    """labeled = [(職業代碼, 圖示 BGR)]：存成個人樣本（cache/icons/，只有指紋不存圖）。回傳新增了幾筆。
    不會改到附在專案的 icon_fingerprints.json。
    防標錯：這個職業已有樣板、但這張明顯更像別的職業時不收（還沒有樣板的職業一律收，標記來自 API 紀錄）。"""
    samples = _load_samples(kind)
    added = 0
    for cls, img in labeled:
        if img is None or img.size == 0:
            continue
        sc = scores(img, kind)
        mine = next((s for s, c in sc if c == cls), None)
        if mine is not None and sc[0][1] != cls and sc[0][0] - mine > MIN_MARGIN[kind]:
            continue
        fp = np.round(fingerprint(to_gray64(img)).astype(np.float64), 2).tolist()
        samples.setdefault(str(cls), []).append(fp)
        samples[str(cls)] = samples[str(cls)][-MAX_SAMPLES:]
        added += 1
    if not added:
        return 0
    save_samples(kind, samples)
    return added


def save_samples(kind, samples):
    """存個人樣本（cache/icons/）。"""
    global _db
    A.write_json(_samples_path(kind), samples)
    _db = None


def export_base(kind, samples):
    """把樣本的中位數寫進附在專案的基本指紋檔（只給 tools/build_icon_fingerprints.py 用）。"""
    global _db
    try:
        with open(DB_PATH, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = {}
    raw["note"] = "職業圖示指紋（邊緣特徵 12x12，非圖片），由 tools/build_icon_fingerprints.py 建立。"
    raw.setdefault(kind, {})
    for c, fps in samples.items():
        if fps:
            raw[kind][c] = np.round(_median(fps).astype(np.float64), 2).tolist()
    A.write_json(DB_PATH, raw, separators=(",", ":"))
    _db = None
