"""索拉雷畫面偵測：判斷是否在「等待入場」（可退出的時段），並讀出隊友名字。

所有座標都是相對遊戲 client area 的比例（以 2560x1369 樣本校正）。
偵測分三關，越後面越貴、越少執行：
  1. bars_present   紅藍比分條（純像素，約 1ms）→ 是否在索拉雷場內
  2. is_waiting     中上文字 OCR（約 30ms）→ 是否「正在等待其他參加者入場」
  3. read_teammates 語音面板 OCR（約 150ms）→ 隊友名字；每場只在等待期間讀幾次
"""
import re
from collections import Counter, defaultdict
from difflib import SequenceMatcher

import cv2
import numpy as np

from solare.session import similar

from solare.ocr import ocr_lines, upscale

# 紅藍比分條：左紅右藍（等待中偏暗、開打後變亮，兩種都要認）
BARS = (0.36, 0.090, 0.64, 0.105)
# 中上狀態文字（「正在等待其他參加者入場…」＋倒數）
CENTER = (0.40, 0.12, 0.60, 0.28)
# 找語音面板標題「索拉雷競技場」的搜尋範圍（面板可被拖動，所以掃右半）
PANEL_SEARCH = (0.50, 0.0, 1.0, 0.60)
# 名字區塊相對標題左下角的偏移與大小（比例）；左邊避開頭像圖示、右邊避開麥克風開關
PANEL_NAMES_DX, PANEL_NAMES_DY = 0.010, 0.012
PANEL_NAMES_W, PANEL_NAMES_H = 0.105, 0.115

# 開打後左右的隊伍欄（等級＋名字），左 = 我方、右 = 敵方
SIDE_LEFT = (0.0, 0.42, 0.135, 0.585)
SIDE_RIGHT = (0.865, 0.42, 1.0, 0.585)
SIDE_LINE = re.compile(r"^(\d{1,3})(\S{2,}?)[•·\-。.]*$")

# 索拉雷面板（遊戲內開啟時）：標題與左上徽章下方的自己分數
SOLARE_PANEL_TITLE = (0.205, 0.17, 0.30, 0.205)
MY_RATING = (0.205, 0.285, 0.26, 0.33)
RATING_RE = re.compile(r"^\d{3,4}$")

WAITING_KEY = "等待其他參加者"
PANEL_KEYS = ("索拉雷", "技場")


def crop(img, region):
    h, w = img.shape[:2]
    x1, y1, x2, y2 = region
    return img[int(h * y1):int(h * y2), int(w * x1):int(w * x2)]


def bars_present(bars_img):
    """bars_img = BARS 區域截圖。左半偏紅、右半偏藍 → 在索拉雷場內。"""
    w = bars_img.shape[1]
    left = bars_img[:, : int(w * 0.28)].reshape(-1, 3).mean(0)   # BGR
    right = bars_img[:, int(w * 0.72):].reshape(-1, 3).mean(0)
    # 剛進場時最暗約 R=31、B=31，開打後 R≈120、B≈80
    red_ok = left[2] > 25 and left[2] > 1.8 * max(left[0], left[1])
    blue_ok = right[0] > 20 and right[0] > 1.4 * right[2]
    return bool(red_ok and blue_ok)


def is_waiting(center_img):
    return WAITING_KEY in "".join(t for t, _ in ocr_lines(upscale(center_img)))


def _find_panel_header(search_img):
    """在搜尋區塊中找「索拉雷競技場」，回傳 (x1, y2) 像素位置；找不到 None。"""
    for text, (x1, _, _, y2) in ocr_lines(search_img):
        if any(k in text for k in PANEL_KEYS):
            return x1, y2
    return None


def read_my_rating(grab):
    """索拉雷面板開著時讀自己的分數；沒開或讀不到回傳 None。先看標題（約 5ms）才讀分數。"""
    if not any(k in t for t, _ in ocr_lines(upscale(grab(SOLARE_PANEL_TITLE), 2)) for k in PANEL_KEYS):
        return None
    for text, _ in ocr_lines(upscale(grab(MY_RATING), 2)):
        if RATING_RE.match(text) and 500 <= int(text) <= 3500:
            return int(text)
    return None


def find_names_region(full_img):
    """在右半畫面找語音面板標題，回傳名字區塊的比例座標；找不到回傳 None。
    整張搜尋約 150ms，所以找到後由 MatchTracker 記住位置，之後只截名字區塊（約 30ms）。"""
    h, w = full_img.shape[:2]
    sx, sy = int(w * PANEL_SEARCH[0]), int(h * PANEL_SEARCH[1])
    hdr = _find_panel_header(crop(full_img, PANEL_SEARCH))
    if hdr is None:
        return None
    hx, hy = (sx + hdr[0]) / w, (sy + hdr[1]) / h
    return (hx + PANEL_NAMES_DX, hy + PANEL_NAMES_DY,
            hx + PANEL_NAMES_DX + PANEL_NAMES_W, hy + PANEL_NAMES_DY + PANEL_NAMES_H)


def is_me(name, my_nick):
    """自己的名字已知，可以比隊友寬鬆：OCR 曾把 QZOXStar 讀成 QZ0XSta「（錯兩字）。"""
    if not my_nick:
        return False
    return similar(name, my_nick) or SequenceMatcher(None, name, my_nick).ratio() >= 0.75


def pad(img, p=24):
    """四周補邊：名字貼在截圖邊緣時 Windows OCR 常整行漏掉（實測「申酉」只有補邊才讀得到）。"""
    return cv2.copyMakeBorder(img, p, p, p, p, cv2.BORDER_REPLICATE)


def read_names(names_img, my_nick):
    """讀名字區塊（不含自己；OCR 可能把自己讀成 QZ0XSta「 之類，所以用相似比對排除）。
    兩種讀法合併（各約 20ms）：
      - 原圖放大 2 倍：實測英數較準（反白會把「傳」讀成「傅」）
      - 只留白字放大 3 倍：實測短中文名較準（「子丑寅卯」原圖版會漏掉中間的字）
    兩邊的寫法都交給 API 驗證，查得到的才採用。補邊：短名字貼邊會整行漏讀。"""
    names = []
    big = pad(names_img)
    for img in (upscale(big, 2), white_only(upscale(big, 3), 80, 120)):
        for text, _ in ocr_lines(img):
            t = clean_name(text.strip("()（）)」「:：;'\"!|.,•·十"))
            if len(t) >= 2 and not is_me(t, my_nick) and t not in names:
                names.append(t)
    return names


def group_names(counts):
    """把錯字版本併到最常見的寫法：回傳 [[主寫法, 錯字…], …]，依次數多到少。"""
    groups = []
    for name, _ in counts.most_common():
        for g in groups:
            if similar(name, g[0]):
                g.append(name)
                break
        else:
            groups.append([name])
    return groups


ROMAN = str.maketrans({"Ⅰ": "I", "Ⅱ": "II", "Ⅲ": "III", "Ⅳ": "IV", "Ⅴ": "V", "Ⅵ": "VI"})
TRAILING_JUNK = re.compile(r"[\-_|.。,·•~]+[一\-_|~]*$")


DIGIT_IN_WORD = re.compile(r"(?<=[A-Za-z])0(?=[A-Za-z])")


def clean_name(name):
    """OCR 名字清理（先把字讀準，少花 API 查詢）：
    - 羅馬數字字元 → 英文字母（WXYYTⅡ → WXYYTII）
    - 夾在英文字母中間的 0 → O（Tek0WzW → TekOWzW；API 名字不分大小寫，等同 TekoWzW）
    - 去掉結尾雜訊（東南西北-一 → 東南西北）"""
    name = DIGIT_IN_WORD.sub("O", name.translate(ROMAN))
    return TRAILING_JUNK.sub("", name).strip()


def rank_spellings(counts):
    """同一個人的幾種寫法排序，最可能的在前：越長越前（OCR 常漏字、很少多字，
    例：子丑卯 vs 子丑寅卯），一樣長看出現次數。大小寫不同視為同一種（API 不分大小寫）。"""
    merged = {}
    for s, n in counts.items():
        key = s.lower()
        if key in merged:
            best, total = merged[key]
            merged[key] = (best if counts[best] >= n else s, total + n)
        else:
            merged[key] = (s, n)
    return [s for s, n in sorted(merged.values(), key=lambda x: (len(x[0]), x[1]), reverse=True)]


def white_only(bgr, s_max=60, v_min=150):
    """只留白色文字（白底黑字）：聊天文字是彩色的，疊在隊伍欄上會干擾 OCR。"""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    keep = (hsv[..., 1] <= s_max) & (hsv[..., 2] >= v_min)
    out = np.full(bgr.shape[:2], 255, np.uint8)
    out[keep] = 0
    return cv2.cvtColor(out, cv2.COLOR_GRAY2BGR)


def read_side(side_img, region):
    """讀一側隊伍欄，回傳 [(名字, 該行中心 y 比例), ...]；只收「等級數字開頭」的行。
    原圖與「只留白字」各讀一次合併：白字版能濾掉疊在上面的聊天文字，原圖版英數字較準。"""
    h = side_img.shape[0]
    P = 24
    big = upscale(pad(side_img, P), 2)           # 補邊：避免貼邊的行被漏掉
    out, seen = [], set()
    for img in (big, white_only(big)):
        for text, (_, y1, _, y2) in ocr_lines(img):
            m = SIDE_LINE.match(text)
            name = clean_name(m.group(2)) if m else ""
            if len(name) >= 2 and name not in seen:
                seen.add(name)
                y_orig = (y1 + y2) / 2 / 2 - P          # 換回原圖座標（放大 2 倍、補邊 P）
                yc = region[1] + (region[3] - region[1]) * y_orig / h
                out.append((name, yc))
    return out


# 隊伍欄三列血條的固定高度（2560x1369 樣本量測）
SIDE_SLOTS = (0.4497, 0.5060, 0.5624)


class SideVote:
    """隊伍欄多張投票，依「列」分組：每側固定三列，同一列讀到的名字都是同一個人的不同寫法。
    （實測 OCR 會讀成「東南西北-一」「WXYYTⅡ」等，用名字相似度分組會變成多出來的人、疊在同一列）"""

    def __init__(self):
        self.slots = defaultdict(Counter)   # 列索引 → {寫法: 次數}
        self.frames = 0

    def add(self, rows):
        self.frames += 1
        for name, y in rows:
            name = clean_name(name)                 # 「越長越可能」排序前一定要先清掉結尾雜訊
            k = min(range(len(SIDE_SLOTS)), key=lambda i: abs(SIDE_SLOTS[i] - y))
            if abs(SIDE_SLOTS[k] - y) < 0.025:       # 離每一列都太遠的（聊天文字等）不收
                self.slots[k][name] += 1

    def result(self, n=3):
        """回傳 [(最可能的寫法, 該列 y, 所有寫法依可能性排序)]，由上到下。"""
        out = []
        for k, c in sorted(self.slots.items()):
            if c:
                spellings = rank_spellings(c)
                out.append((spellings[0], SIDE_SLOTS[k], spellings))
        return out[:n]

    def ready(self, n=3):
        rows = self.result(n)
        return (self.frames >= 3 and len(rows) == n
                and all(sum(self.slots[k].values()) >= 2 for k in self.slots))


MAX_NAME_GROUPS = 4   # 最多回報幾組名字（含 OCR 怪字串），避免雜訊消耗 API 額度


class TeammateVote:
    """語音面板名字累積。名字「第一次出現就回報」：有人自動進頻道後會手動退出，
    等第二次可能就看不到了。讀錯的怪字串交給 API 驗證淘汰（查得到的優先採用）。
    名字一旦出現就保留，之後退出頻道也不影響。"""

    def __init__(self):
        self.counts = Counter()
        self.frames = 0

    def add(self, names):
        self.frames += 1
        self.counts.update({clean_name(n) for n in names})

    def groups(self):
        """[[最可能的寫法, 其他寫法…], …]：每組＝一個人；組依出現次數排序，組內依 rank_spellings。"""
        out = []
        for g in group_names(self.counts)[:MAX_NAME_GROUPS]:
            out.append(rank_spellings({s: self.counts[s] for s in g}))
        return out

    def candidates(self):
        return self.groups()


IDLE, WAITING, IN_MATCH = "idle", "waiting", "in_match"
LEAVE_MISSES = 8        # 連續幾次沒看到紅藍條才算離場（比賽中偶有灰畫面）
START_CONFIRM = 2       # 等待中連續幾次讀不到等待文字才算開打（防單張 OCR 失誤）
IDLE_CONFIRM = 3        # 有紅藍條但連續幾次都不是等待畫面 → 視為中途加入的比賽
PANEL_MAX_FRAMES = 8    # 隊伍欄最多讀幾次；面板標題找幾次找不到就回報
NAMES_EMPTY_RESET = 3   # 名字區塊連續幾次讀不到字 → 面板可能被拖走，重新找標題
MY_RATING_EVERY = 3     # 場外每幾次 tick 看一次索拉雷面板（讀自己分數，約 5ms）


class MatchTracker:
    """每次 tick 傳入取圖函式，回傳事件列表。實際偵測與樣本重播共用。

    grab(region) → 該比例區域的 BGR 圖；grab(None) → 整張畫面。
    事件：("waiting",) 進入等待；("teammates", [[寫法…], …]) 出現新名字或新寫法就回報（每組＝一人；陸續進頻道會回報多次；
          呼叫端查到兩位後呼叫 teammates_done() 停止讀面板）；
          ("panel_missing",) 一直找不到語音面板；("started",) 開打（不能退了）；
          ("sides", 我方列, 敵方列, 我方在哪邊 "left"/"right") 讀到左右隊伍欄，列 = (名字, y比例, 錯字候選)；
          ("left",) 離場；
          ("my_rating", 分數) 場外開著索拉雷面板時讀到自己的分數（有變才回報）。
    省資源：平常只看紅藍條；中上文字 OCR 只在等待期間；面板先整張找一次標題，之後只截名字區塊，
           兩位隊友都查到就停；隊伍欄讀夠就停。
    """

    def __init__(self, my_nick, debug_dir=None):
        self.my_nick = my_nick
        self.debug_dir = debug_dir   # 設定時：每次讀名字都存下截圖與 OCR 結果（診斷讀錯用）
        self.state = IDLE
        self.misses = 0
        self.nowait = 0
        self.sides = None   # 開打後讀隊伍欄的投票；讀完設回 None
        self.idle_ticks = 0
        self.my_rating = None

    def _enter_match(self):
        self.state = IN_MATCH
        self.sides = (SideVote(), SideVote(), [0])

    def _enter_waiting(self):
        self.state = WAITING
        self.vote = TeammateVote()
        self.names_region = None
        self.header_tries = 0
        self.empty_streak = 0
        self.reported = set()
        self.panel_done = False

    def teammates_done(self):
        """兩位隊友都已在 API 查到 → 停止讀面板（由呼叫端在驗證完後告知）。"""
        self.panel_done = True

    def tick(self, grab):
        ev = []
        if not bars_present(grab(BARS)):
            self.misses += 1
            if self.state != IDLE and self.misses >= LEAVE_MISSES:
                self.state, self.sides, self.nowait = IDLE, None, 0
                ev.append(("left",))
            elif self.state == IDLE:
                self._tick_my_rating(grab, ev)
            return ev
        self.misses = 0

        if self.state == IN_MATCH:
            self._tick_sides(grab, ev)
            return ev

        waiting = is_waiting(grab(CENTER))
        if not waiting:
            self.nowait += 1
            if self.state == IDLE and self.nowait >= IDLE_CONFIRM:
                self._enter_match()     # 中途才開程式／已開打：不做進場判斷，只讀隊伍欄
            elif self.state == WAITING and self.nowait >= START_CONFIRM:
                # 等待文字讀不到「不等於」開打（關語音頻道等操作會擋住／讀不到，實際誤判過）。
                # 要看到開打的實際證據：左右隊伍欄都出現了，才算開打。
                lr = read_side(grab(SIDE_LEFT), SIDE_LEFT)
                rr = read_side(grab(SIDE_RIGHT), SIDE_RIGHT)
                if lr and rr:
                    self._enter_match()
                    left, right, _ = self.sides
                    left.add(lr)                    # 剛讀到的直接算進投票，不浪費
                    right.add(rr)
                    ev.append(("started",))
            return ev
        self.nowait = 0
        if self.state == IDLE:
            self._enter_waiting()
            ev.append(("waiting",))
        self._tick_panel(grab, ev)
        return ev

    def _debug(self, tag, img, result):
        """存下這次 OCR 的輸入圖與結果：cache/debug/<時間>_<tag>.png ＋ ocr.txt。"""
        if not self.debug_dir or img is None:
            return
        import os
        import time
        import cv2
        os.makedirs(self.debug_dir, exist_ok=True)
        name = time.strftime("%Y%m%d_%H%M%S") + f"_{tag}"
        cv2.imencode(".png", img)[1].tofile(os.path.join(self.debug_dir, name + ".png"))
        with open(os.path.join(self.debug_dir, "ocr.txt"), "a", encoding="utf-8") as f:
            f.write(f"{name}\t{result}\n")

    def _tick_my_rating(self, grab, ev):
        """場外每 MY_RATING_EVERY 次看一次索拉雷面板；分數有變才回報 ("my_rating", 分數)。"""
        self.idle_ticks += 1
        if self.idle_ticks % MY_RATING_EVERY:
            return
        r = read_my_rating(grab)
        if r is not None and r != self.my_rating:
            self.my_rating = r
            ev.append(("my_rating", r))

    def _tick_panel(self, grab, ev):
        if self.panel_done:
            return                       # 兩位隊友都查到了，不再 OCR
        if self.names_region is None:
            self.header_tries += 1
            full = grab(None)
            self.names_region = find_names_region(full)
            if self.names_region is None:
                if self.header_tries == PANEL_MAX_FRAMES:
                    self._debug("panel_missing_full", full, "找不到語音面板標題")
                    ev.append(("panel_missing",))
                return
        img = grab(self.names_region)
        names = read_names(img, self.my_nick)
        self._debug("panel", img, names)
        self.empty_streak = 0 if names else self.empty_streak + 1
        if self.empty_streak >= NAMES_EMPTY_RESET:
            self.names_region, self.empty_streak = None, 0
        self.vote.add(names)
        groups = self.vote.candidates()
        spellings = {s for g in groups for s in g}
        if spellings - self.reported:   # 新名字或新寫法（第一次看到就回報；錯字查不到時要能改查正確寫法）
            self.reported |= spellings
            ev.append(("teammates", groups))

    def _tick_sides(self, grab, ev):
        if not self.sides:
            return
        left, right, tries = self.sides
        li, ri = grab(SIDE_LEFT), grab(SIDE_RIGHT)
        lr, rr = read_side(li, SIDE_LEFT), read_side(ri, SIDE_RIGHT)
        self._debug("left", li, [n for n, _ in lr])
        self._debug("right", ri, [n for n, _ in rr])
        left.add(lr)
        right.add(rr)
        tries[0] += 1
        if (left.ready() and right.ready()) or tries[0] >= PANEL_MAX_FRAMES:
            # 我方不一定在左邊（看分到紅色或黑色太陽）：有自己名字的那一欄才是我方
            lr, rr = left.result(), right.result()

            def has_me(row):                       # 任一寫法像自己就算（OCR 可能讀成 QZ0XSta）
                return any(is_me(v, self.my_nick) for v in row[2])
            me_right = any(has_me(r) for r in rr) and not any(has_me(r) for r in lr)
            mine_rows, enemy_rows, mine_side = (rr, lr, "right") if me_right else (lr, rr, "left")
            mine = [r for r in mine_rows if not has_me(r)]
            ev.append(("sides", mine, enemy_rows, mine_side))
            self.sides = None
