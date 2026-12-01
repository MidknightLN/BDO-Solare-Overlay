"""畫面版面：依遊戲畫面大小與「介面縮放比例」算出各偵測區域（自動校正）。

黑色沙漠的介面大小以像素計算、跟解析度無關（2560x1369 與 1920x1080 在介面 100% 時，
比分條頂端都在 112px、隊伍欄列距都約 77px），各元件固定貼齊某個錨點：
  比分條／中上文字：畫面上方正中央     隊伍欄：左右邊緣、上下置中     伺服器：右上角
所以只要知道縮放比例 s，位置 = 錨點 + 參考像素 × s。
s 從比分條量：s = 比分條頂端距離 / 112（介面設定 50%～200%；實測設 60% 時實際約 0.70，
所以不直接用 GameOption.txt 的值，而是從畫面量）。

參考值（s = 1）由 2560x1369、介面 100% 的樣本量測；Layout(2560, 1369, 1) 會得到原本寫死的區域。
回傳的區域一律是比例 (x1, y1, x2, y2)，可直接給 detector.crop() 與 grab() 用。
"""

BAR_TOP = 112.0          # 比分條頂端距離畫面頂端（px，s=1）
S_MIN, S_MAX = 0.45, 2.1  # 合理的縮放範圍（介面 50%～200%，留一點餘裕）

# 參考像素（s = 1）
BARS_HALF_W, BARS_Y = 358.4, (123.2, 143.7)          # 比分條取色區（中央往左右、距頂端）
CENTER_HALF_W, CENTER_Y = 256.0, (164.3, 383.3)      # 中上「等待其他參加者」文字
SIDE_W, SIDE_Y = 345.6, (-109.5, 116.4)              # 隊伍欄寬度、上下範圍（相對畫面垂直中心）
SLOT_MID, SLOT_GAP = 4.5, 77.15                      # 中間那列相對垂直中心的偏移、列距
SERVER_W, SERVER_H = 204.8, 41.1                     # 右上角伺服器
PANEL_DX, PANEL_DY, PANEL_W, PANEL_H = 25.6, 16.4, 268.8, 157.4      # 語音面板名字區（相對標題左下角）
VOICE_DX0, VOICE_DX1, VOICE_SIZE, VOICE_GAP = -64.0, 89.6, 35.8, 3.84  # 語音面板圖示帶、圖示大小、圖示與名字距離
VOICE_ME_DX, VOICE_ME_DY = 51.0, 47.0                # 語音面板裡自己的名字：在標題左下角右邊、下方多少（找不到標題時用）
CANVAS_EDGE_L, CANVAS_EDGE_R = 314.9, 312.3          # 血條旁資訊：左欄右緣距左邊、右欄左緣距右邊
CANVAS_FONT, CANVAS_STRIP = 14.4, 41.1               # 字高、底條高
# 索拉雷面板（場外打開時讀自己的分數）：假設跟著畫面中心縮放（只在 2560x1369 驗證過）
PANEL_TITLE = (-755.2, -451.8, -512.0, -404.0)
MY_RATING = (-755.2, -294.3, -614.4, -232.7)

# 找比分條的搜尋範圍（比例）：涵蓋介面 50%～200%
BARS_SEARCH = (0.25, 0.0, 0.75, 0.30)


class Layout:
    def __init__(self, w=2560, h=1369, s=1.0):
        self.w, self.h, self.s = float(w), float(h), float(s)

    def _r(self, x1, y1, x2, y2):
        """像素 → 比例，並夾在畫面內。"""
        w, h = self.w, self.h
        return (max(0.0, x1 / w), max(0.0, y1 / h), min(1.0, x2 / w), min(1.0, y2 / h))

    def _top_center(self, half_w, ys):
        s, cx = self.s, self.w / 2
        return self._r(cx - half_w * s, ys[0] * s, cx + half_w * s, ys[1] * s)

    @property
    def bars(self):
        return self._top_center(BARS_HALF_W, BARS_Y)

    @property
    def center(self):
        return self._top_center(CENTER_HALF_W, CENTER_Y)

    @property
    def side_left(self):
        s, cy = self.s, self.h / 2
        return self._r(0, cy + SIDE_Y[0] * s, SIDE_W * s, cy + SIDE_Y[1] * s)

    @property
    def side_right(self):
        s, cy = self.s, self.h / 2
        return self._r(self.w - SIDE_W * s, cy + SIDE_Y[0] * s, self.w, cy + SIDE_Y[1] * s)

    @property
    def slots(self):
        """隊伍欄三列血條中心的 y（比例）。"""
        s, cy = self.s, self.h / 2
        return tuple((cy + (SLOT_MID + k * SLOT_GAP) * s) / self.h for k in (-1, 0, 1))

    @property
    def slot_tolerance(self):
        """讀到的行離某一列多近才算那一列（比例）。"""
        return 0.42 * SLOT_GAP * self.s / self.h

    @property
    def server(self):
        s = self.s
        return self._r(self.w - SERVER_W * s, 0, self.w, SERVER_H * s)

    def _center_box(self, box):
        s, cx, cy = self.s, self.w / 2, self.h / 2
        x1, y1, x2, y2 = box
        return self._r(cx + x1 * s, cy + y1 * s, cx + x2 * s, cy + y2 * s)

    @property
    def panel_title(self):
        return self._center_box(PANEL_TITLE)

    @property
    def my_rating(self):
        return self._center_box(MY_RATING)

    def names_region(self, hx, hy):
        """語音面板標題左下角 (hx, hy)（比例）→ 名字區（比例）。"""
        s = self.s
        x = hx * self.w + PANEL_DX * s
        y = hy * self.h + PANEL_DY * s
        return self._r(x, y, x + PANEL_W * s, y + PANEL_H * s)

    def header_from_me(self, mx, my):
        """語音面板裡自己的名字（文字左緣 mx、中心 my，比例）→ 推回標題左下角（比例）。不靠標題文字，任何語言都能用。"""
        return (mx * self.w - VOICE_ME_DX * self.s) / self.w, (my * self.h - VOICE_ME_DY * self.s) / self.h

    def voice_strip(self, names_region):
        """名字區 → 左邊的職業圖示帶 (sx0, sx1)（比例）。"""
        x1 = names_region[0] * self.w
        return (x1 + VOICE_DX0 * self.s) / self.w, (x1 + VOICE_DX1 * self.s) / self.w

    @property
    def voice_icon(self):
        """語音面板圖示邊長、圖示右緣到名字文字的距離（畫面寬度比例）。"""
        return VOICE_SIZE * self.s / self.w, VOICE_GAP * self.s / self.w

    @property
    def ocr_scale(self):
        """小字放大倍率：介面越小放越大（OCR 太小的字讀不出來）。"""
        return max(2, min(5, round(3 / self.s)))


def scale_from_bar_top(top_px):
    """比分條頂端距離（px）→ 縮放比例；不合理時回傳 None。"""
    s = top_px / BAR_TOP
    return s if S_MIN <= s <= S_MAX else None


def find_bars(img, w_full=None):
    """在 BARS_SEARCH 截圖中找紅藍比分條（左紅右藍、橫跨畫面中央的一條橫帶）。
    回傳 (頂端 y, 底端 y)（截圖內像素）；找不到回傳 None。只看像素顏色，約數毫秒。"""
    import numpy as np
    if img is None or img.size == 0:
        return None
    h, w = img.shape[:2]
    a = img.astype(np.int16)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    red = (r > 25) & (r > 1.8 * np.maximum(b, g))
    blue = (b > 20) & (b > 1.4 * r) & (g > 0.5 * b)
    cx = w // 2
    need = max(12, int(0.04 * w))                      # 每列至少要有這麼多紅／藍像素
    rows = (red[:, :cx].sum(1) >= need) & (blue[:, cx:].sum(1) >= need)
    ys = np.flatnonzero(rows)
    if ys.size == 0:
        return None
    # 取最長的連續列（比分條是一條橫帶；中間偶有 1～2 列雜訊斷開）
    best, start, prev = (0, -1, -1), ys[0], ys[0]
    for y in list(ys[1:]) + [10 ** 9]:
        if y - prev > 3:
            if prev - start > best[0]:
                best = (prev - start, start, prev)
            start = y
        prev = y
    height, top, bottom = best
    if height < 8:
        return None
    return int(top), int(bottom) + 1
