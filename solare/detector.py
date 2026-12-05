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
from solare import layout as L

# 以下區域是 2560x1369、介面 100% 的值（solare.layout.Layout() 的預設）；
# 實際偵測用 MatchTracker.layout（依畫面大小與介面縮放比例自動調整）
_L0 = L.Layout()
# 紅藍比分條：左紅右藍（等待中偏暗、開打後變亮，兩種都要認）
BARS = (0.36, 0.090, 0.64, 0.105)
# 中上狀態文字（「正在等待其他參加者入場…」＋倒數）
CENTER = (0.40, 0.12, 0.60, 0.28)
# 找語音面板標題「索拉雷競技場」的搜尋範圍（面板可被拖動，所以掃右半）
PANEL_SEARCH = (0.50, 0.0, 1.0, 0.60)
# 名字區塊相對標題左下角的偏移與大小（比例）；左邊避開頭像圖示、右邊避開麥克風開關
PANEL_NAMES_DX, PANEL_NAMES_DY = 0.010, 0.012
PANEL_NAMES_W, PANEL_NAMES_H = 0.105, 0.115
# 名字左邊的職業圖示：截一條比較寬的帶（標題位置每次讀到的 x 會差二十幾像素），
# 再依每個名字文字的起點往左切圖示（比例；2560x1369 樣本量測）
VOICE_STRIP_DX0, VOICE_STRIP_DX1 = -0.025, 0.035

# 開打後左右的隊伍欄（等級＋名字），左 = 我方、右 = 敵方
SIDE_LEFT = (0.0, 0.42, 0.135, 0.585)
SIDE_RIGHT = (0.865, 0.42, 1.0, 0.585)
SIDE_LINE = re.compile(r"^(\d{1,3})(\S{2,}?)[•·\-。.]*$")

# 索拉雷面板（遊戲內開啟時）：標題與左上徽章下方的自己分數
SOLARE_PANEL_TITLE = (0.205, 0.17, 0.30, 0.205)
MY_RATING = (0.205, 0.285, 0.26, 0.33)
RATING_RE = re.compile(r"^\d{3,4}$")

# 右上角伺服器名稱（例：平常「巴雷諾斯-3」，進索拉雷後是另一個伺服器「馬羅尼-2」）
SERVER = (0.92, 0.0, 1.0, 0.03)
SERVER_RE = re.compile(r"([^\W\d_]{2,}?)\s*[-一－—~]\s*(\d{1,2})")
# 介面小時字很小、常漏字（「馬羅尼-2」讀成「馬.它一2」）：取時間（AM/PM）前面那一段當伺服器文字，用相似度比對
SERVER_TOKEN = re.compile(r"^(.*?\d{1,2})\s*[APＡＰ][MVＭ]?\s*\d")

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


def find_bars(img):
    """比分條在 layout.BARS_SEARCH 截圖中的 (頂端, 底端) 像素；找不到 None。"""
    return L.find_bars(img)


def read_server(img, scale=3):
    """右上角伺服器文字（時間前面那一段，例「馬羅尼一2」）；讀不到回傳 None（約 40ms）。
    scale：放大倍率（介面越小字越小，要放越大）。字可能讀錯幾個，比對用 same_server()。"""
    for text, _ in ocr_lines(upscale(img, scale)):
        t = text.replace(" ", "")
        m = SERVER_TOKEN.match(t)
        if m and len(m.group(1)) >= 2:
            return m.group(1)
        m = SERVER_RE.search(t)
        if m:
            return f"{m.group(1)}-{m.group(2)}"
    return None


def same_server(a, b):
    """兩次讀到的伺服器文字是不是同一個：最後的編號要一樣，而且文字夠像（容許漏字、錯字）。
    實測：同伺服器漏字版本相似度 0.67～0.89；不同伺服器（馬羅尼-2 vs 巴雷諾斯-3）約 0.2。"""
    if a == b:
        return True
    if a[-1:] != b[-1:]:
        return False
    return SequenceMatcher(None, a, b).ratio() >= 0.5


ARENA_SERVER = "馬羅尼"   # 繁中用戶端：競技場一定在這個伺服器（後面的編號不一定），場外是其他伺服器


def server_name(s):
    """伺服器文字去掉後面的編號：「馬羅尼一2」→「馬羅尼」。"""
    return re.sub(r"\s*[-一－—~]?\s*\d{1,2}$", "", s)


def is_arena_server(s):
    """右上角伺服器是不是競技場：名字（不看編號）像「馬羅尼」或 config.json keywords.arena_server 填的名字。
    OCR 常漏字、錯字（馬、馬它、馬尼、馬羅戹）：第一個字一樣、或相似度夠就算。"""
    name = server_name(s)
    for k in _keys("arena_server", (ARENA_SERVER,)):
        if name and (name[0] == k[0] or SequenceMatcher(None, name, k).ratio() >= 0.5):
            return True
    return False


def arena_server_known():
    """知不知道競技場伺服器的名字：繁中用戶端（沒有自訂其他語言的關鍵字）或 config 有填 arena_server。"""
    from solare import advisor as A
    return bool(A.KEYWORDS.get("arena_server")) or not any(A.KEYWORDS.get(k) for k in ("waiting", "voice_panel"))


def _keys(kind, builtin):
    """內建繁中關鍵字＋config.json 自訂的其他語言關鍵字。"""
    from solare import advisor as A
    return tuple(builtin) + tuple(A.KEYWORDS.get(kind, ()))


def is_waiting(center_img):
    text = "".join(t for t, _ in ocr_lines(upscale(center_img)))
    return any(k in text for k in _keys("waiting", (WAITING_KEY,)))


def _find_panel_header(search_img, my_nick=None, layout=None, origin=(0, 0)):
    """在搜尋區塊中找語音面板標題「索拉雷競技場」，回傳 (標題左下角 x, y 像素位置, 量到的縮放比例或 None)；找不到 None。
    找不到標題時（其他語言、標題沒讀到）改找自己的家門名稱：語音面板第一個就是自己，從名字位置推回標題位置。
    標題和自己的名字都讀到時，用兩者的上下距離量縮放比例（跟比分條無關的第二個量法）。"""
    lines = ocr_lines(search_img)
    me = None
    if my_nick:
        me = next(((x1, (y1 + y2) / 2) for text, (x1, y1, _, y2) in lines if is_me(text, my_nick)), None)
    for text, (x1, _, _, y2) in lines:
        if any(k in text for k in _keys("voice_panel", PANEL_KEYS)):
            s = (me[1] - y2) / L.VOICE_ME_DY if me and me[1] > y2 else None
            return x1, y2, (s if s is not None and L.S_MIN <= s <= L.S_MAX else None)
    if me and layout is not None:
        h, w = layout.h, layout.w
        hx, hy = layout.header_from_me((origin[0] + me[0]) / w, (origin[1] + me[1]) / h)
        return hx * w - origin[0], hy * h - origin[1], None
    return None


def read_my_rating(grab, layout=_L0):
    """索拉雷面板開著時讀自己的分數；沒開或讀不到回傳 None。先看標題（約 5ms）才讀分數。"""
    k = layout.ocr_scale
    if not any(key in t for t, _ in ocr_lines(upscale(grab(layout.panel_title), k)) for key in _keys("solare_panel", PANEL_KEYS)):
        return None
    for text, _ in ocr_lines(upscale(grab(layout.my_rating), k)):
        if RATING_RE.match(text) and 500 <= int(text) <= 3500:
            return int(text)
    return None


PANEL_SCALE_DIFF = 0.15   # 語音面板量到的縮放比例跟目前的差超過這麼多（比例）→ 改用面板量到的


def find_names_region(full_img, layout=None, my_nick=None):
    """在右半畫面找語音面板標題，回傳名字區塊的比例座標；找不到回傳 None。"""
    found = find_names_region_scale(full_img, layout, my_nick)
    return found[0] if found else None


def find_names_region_scale(full_img, layout=None, my_nick=None):
    """同 find_names_region，另外回傳名字區塊用的縮放比例：(區塊, 縮放比例)；找不到回傳 None。
    整張搜尋約 150ms，所以找到後由 MatchTracker 記住位置，之後只截名字區塊（約 30ms）。
    名字區塊大小依介面縮放比例（layout.s）；面板量到的比例跟它差很多時（比分條量錯）改用面板的。"""
    h, w = full_img.shape[:2]
    s = layout.s if layout else 1.0
    sx, sy = int(w * PANEL_SEARCH[0]), int(h * PANEL_SEARCH[1])
    hdr = _find_panel_header(crop(full_img, PANEL_SEARCH), my_nick, L.Layout(w, h, s), (sx, sy))
    if hdr is None:
        return None
    hx, hy, measured = hdr
    if measured is not None and abs(measured - s) > PANEL_SCALE_DIFF * s:
        s = measured
    return L.Layout(w, h, s).names_region((sx + hx) / w, (sy + hy) / h), s


def is_me(name, my_nick):
    """自己的名字已知，可以比隊友寬鬆：OCR 曾把 QZOXStar 讀成 QZ0XSta「（錯兩字）。"""
    if not my_nick:
        return False
    return similar(name, my_nick) or SequenceMatcher(None, name, my_nick).ratio() >= 0.75


def pad(img, p=24):
    """四周補邊：名字貼在截圖邊緣時 Windows OCR 常整行漏掉（實測「申酉」只有補邊才讀得到）。"""
    return cv2.copyMakeBorder(img, p, p, p, p, cv2.BORDER_REPLICATE)


def read_names(names_img, my_nick):
    return [n for n, _, _ in read_names_pos(names_img, my_nick)]


def read_names_pos(names_img, my_nick):
    """讀名字區塊 → [(名字, 該行中心 y 佔區塊高度的比例, 文字起點 x 佔區塊寬度的比例)]（不含自己；OCR 可能把自己讀成 QZ0XSta「 之類，所以用相似比對排除）。
    兩種讀法合併（各約 20ms）：
      - 原圖放大 2 倍：實測英數較準（反白會把「傳」讀成「傅」）
      - 只留白字放大 3 倍：實測短中文名較準（「子丑寅卯」原圖版會漏掉中間的字）
    兩邊的寫法都交給 API 驗證，查得到的才採用。補邊：短名字貼邊會整行漏讀。"""
    names, seen = [], set()
    P = 24
    h, w = names_img.shape[:2]
    big = pad(names_img, P)
    for scale, img in ((2, upscale(big, 2)), (3, white_only(upscale(big, 3), 80, 120))):
        for text, (x1, y1, _, y2) in ocr_lines(img):
            t = clean_name(text.strip("()（）)」「:：;'\"!|.,•·十"))
            if len(t) >= 2 and not is_me(t, my_nick) and t not in seen:
                seen.add(t)
                names.append((t, ((y1 + y2) / 2 / scale - P) / h, (x1 / scale - P) / w))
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
BAR_IN_WORD = re.compile(r"(?<=[A-Za-z])\|(?=[A-Za-z])")     # OCR 常把小寫 l 讀成 |（BlueWolf → B|ueWo|f）


def clean_name(name):
    """OCR 名字清理（先把字讀準，少花 API 查詢）：
    - 羅馬數字字元 → 英文字母（WXYYTⅡ → WXYYTII）
    - 夾在英文字母中間的 0 → O（Tek0WzW → TekOWzW；API 名字不分大小寫，等同 TekoWzW）
    - 去掉結尾雜訊（東南西北-一 → 東南西北）"""
    name = BAR_IN_WORD.sub("l", DIGIT_IN_WORD.sub("O", name.translate(ROMAN)))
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


def read_side(side_img, region, scales=(2,), white=True):
    """讀一側隊伍欄，回傳 [(名字, 該行中心 y 比例), ...]；只收「等級數字開頭」的行。
    原圖與「只留白字」各讀一次合併：白字版能濾掉疊在上面的聊天文字，原圖版英數字較準。
    scales：放大倍率（同一行在某些倍率會整行讀不到，例：「72 晴雨天」2 倍讀不到、1 倍與 3 倍讀得到）。"""
    h = side_img.shape[0]
    P = 24
    out, seen = [], set()
    for sc in scales:
        big = upscale(pad(side_img, P), sc)          # 補邊：避免貼邊的行被漏掉
        for img in ((big, white_only(big)) if white else (big,)):
            for text, (_, y1, _, y2) in ocr_lines(img):
                m = SIDE_LINE.match(text)
                name = clean_name(m.group(2)) if m else ""
                if len(name) >= 2 and name not in seen:
                    seen.add(name)
                    y_orig = (y1 + y2) / 2 / sc - P          # 換回原圖座標（放大 sc 倍、補邊 P）
                    yc = region[1] + (region[3] - region[1]) * y_orig / h
                    out.append((name, yc))
    return out


SIDE_RETRY_SCALES = (1, 3)   # 某一列這張讀不到名字時，那一側再用這些倍率讀一次


# 隊伍欄三列血條的固定高度（2560x1369 樣本量測）
SIDE_SLOTS = (0.4497, 0.5060, 0.5624)


class SideVote:
    """隊伍欄多張投票，依「列」分組：每側固定三列，同一列讀到的名字都是同一個人的不同寫法。
    （實測 OCR 會讀成「東南西北-一」「WXYYTⅡ」等，用名字相似度分組會變成多出來的人、疊在同一列）"""

    def __init__(self, slots=SIDE_SLOTS, tolerance=0.025):
        self.rows_y, self.tol = tuple(slots), tolerance   # 三列血條中心 y（比例）、容許誤差
        self.slots = defaultdict(Counter)   # 列索引 → {寫法: 次數}
        self.icons = defaultdict(list)      # 列索引 → [職業圖示]（每列最多 ICONS_PER_NAME 張）
        self.frames = 0

    def add(self, rows, icon_of=None):
        """icon_of(y) → 該列的職業圖示（BGR）；不給就不收圖示。"""
        self.frames += 1
        for name, y in rows:
            name = clean_name(name)                 # 「越長越可能」排序前一定要先清掉結尾雜訊
            k = min(range(len(self.rows_y)), key=lambda i: abs(self.rows_y[i] - y))
            if abs(self.rows_y[k] - y) < self.tol:   # 離每一列都太遠的（聊天文字等）不收
                self.slots[k][name] += 1
                if icon_of and len(self.icons[k]) < ICONS_PER_NAME:
                    icon = icon_of(self.rows_y[k])
                    if icon is not None:
                        self.icons[k].append(icon)

    def result(self, n=3):
        """回傳 [(最可能的寫法, 該列 y, 所有寫法依可能性排序, 圖示判斷的職業或 None, 圖示列表)]，由上到下。"""
        from solare import icons
        out = []
        for k, c in sorted(self.slots.items()):
            if c:
                spellings = rank_spellings(c)
                out.append((spellings[0], self.rows_y[k], spellings, icons.vote(self.icons[k], "side"),
                            self.icons[k]))
        return out[:n]

    def slot_of(self, y):
        """y 比例 → 列索引；離每一列都太遠回傳 None。"""
        k = min(range(len(self.rows_y)), key=lambda i: abs(self.rows_y[i] - y))
        return k if abs(self.rows_y[k] - y) < self.tol else None

    def empty_slots(self, rows=()):
        """還沒讀到任何名字的列（也不在這張剛讀到的 rows 裡）。"""
        got = {self.slot_of(y) for _, y in rows}
        return [k for k in range(len(self.rows_y)) if not self.slots.get(k) and k not in got]

    def ready(self, n=3):
        rows = self.result(n)
        return (self.frames >= 3 and len(rows) == n
                and all(sum(self.slots[k].values()) >= 2 for k in self.slots))


MAX_NAME_GROUPS = 4   # 最多回報幾組名字（含 OCR 怪字串），避免雜訊消耗 API 額度
ICONS_PER_NAME = 5    # 每個人最多留幾張職業圖示（多張投票；也用來在賽後學習）


class TeammateVote:
    """語音面板名字累積。名字「第一次出現就回報」：有人自動進頻道後會手動退出，
    等第二次可能就看不到了。讀錯的怪字串交給 API 驗證淘汰（查得到的優先採用）。
    名字一旦出現就保留，之後退出頻道也不影響。"""

    def __init__(self):
        self.counts = Counter()
        self.icons = defaultdict(list)      # 寫法 → [語音面板職業圖示]
        self.frames = 0

    def add(self, names, icons_by_name=None):
        self.frames += 1
        self.counts.update({clean_name(n) for n in names})
        for n, icon in (icons_by_name or {}).items():
            n = clean_name(n)
            if icon is not None and len(self.icons[n]) < ICONS_PER_NAME:
                self.icons[n].append(icon)

    def icons_for(self, nick):
        """這個人（含 OCR 錯字寫法）在語音面板截到的所有職業圖示。"""
        from solare.session import similar
        return [i for n, lst in self.icons.items() if n.lower() == nick.lower() or similar(n, nick) for i in lst]

    def groups(self):
        """[[最可能的寫法, 其他寫法…], …]：每組＝一個人；組依出現次數排序，組內依 rank_spellings。"""
        out = []
        for g in group_names(self.counts)[:MAX_NAME_GROUPS]:
            out.append(rank_spellings({s: self.counts[s] for s in g}))
        return out

    def candidates(self):
        return self.groups()


IDLE, WAITING, IN_MATCH = "idle", "waiting", "in_match"
LEAVE_MISSES = 8        # 連續幾次沒看到紅藍條才算離場（比賽中偶有灰畫面）……
LEAVE_SECONDS = 8.0     # ……而且要連續消失這麼多秒（等待時每 0.4 秒看一次，只看次數會 3 秒就誤判離場）
LEAVE_SECONDS_SERVER = 30.0   # 讀得到競技場伺服器時，紅藍條只當備用：要消失這麼久才算離場
SERVER_EVERY = 2.0      # 等待／對戰中每幾秒看一次右上角伺服器
OUTSIDE_SERVER_EVERY = 10.0   # 場外每幾秒記一次右上角伺服器（判斷紅藍條是不是誤判）
SERVER_OFF_CONFIRM = 2  # 連續幾次讀到「不是競技場伺服器」才算離場
START_CONFIRM = 2       # 等待中連續幾次讀不到等待文字才算開打（防單張 OCR 失誤）
IDLE_CONFIRM = 3        # 有紅藍條但連續幾次都不是等待畫面 → 視為中途加入的比賽
WAIT_CONFIRM = 2        # 讀不到等待文字時：有紅藍條、連續幾次沒有隊伍欄 → 視為等待入場（不靠文字）
PANEL_MAX_FRAMES = 8    # 隊伍欄最多讀幾次；面板標題找幾次找不到就回報
NAMES_EMPTY_RESET = 3   # 名字區塊連續幾次讀不到字 → 面板可能被拖走，重新找標題
MY_RATING_EVERY = 3     # 場外每幾次 tick 看一次索拉雷面板（讀自己分數，約 5ms）
DEBUG_KEEP_DAYS = 7     # cache/debug 只留最近幾天的截圖與紀錄


def prune_debug(debug_dir, days=DEBUG_KEEP_DAYS, now=None):
    """刪掉 debug_dir 裡超過 days 天的截圖（檔名開頭 YYYYMMDD_），ocr.txt／events.txt 只留這段期間的行。"""
    import os
    import time
    if not os.path.isdir(debug_dir):
        return
    cut = time.strftime("%Y%m%d", time.localtime((now or time.time()) - days * 86400))
    cut_dash = f"{cut[:4]}-{cut[4:6]}-{cut[6:]}"
    for name in os.listdir(debug_dir):
        if name.endswith(".png") and name[:8].isdigit() and name[:8] < cut:
            try:
                os.remove(os.path.join(debug_dir, name))
            except OSError:
                pass
    for log, key in (("ocr.txt", lambda ln: ln[:8]), ("events.txt", lambda ln: ln[:10])):
        path = os.path.join(debug_dir, log)
        limit = cut if log == "ocr.txt" else cut_dash
        try:
            with open(path, encoding="utf-8") as f:
                lines = f.readlines()
            keep = [ln for ln in lines if key(ln) >= limit]
            if len(keep) < len(lines):
                with open(path, "w", encoding="utf-8") as f:
                    f.writelines(keep)
        except OSError:
            pass


class MatchTracker:
    """每次 tick 傳入取圖函式，回傳事件列表。實際偵測與樣本重播共用。

    grab(region) → 該比例區域的 BGR 圖；grab(None) → 整張畫面。
    事件：("waiting",) 進入等待；("teammates", [[寫法…], …]) 出現新名字或新寫法就回報（每組＝一人；陸續進頻道會回報多次；
          呼叫端查到兩位後呼叫 teammates_done() 停止讀面板）；
          ("panel_missing",) 一直找不到語音面板；("started",) 開打（不能退了）；
          ("sides", 我方列, 敵方列, 我方在哪邊 "left"/"right") 讀到左右隊伍欄，列 = (名字, y比例, 錯字候選)；
          ("survival", 紀錄) 離場時：這場每秒的血條紀錄（survival.HpLog.record）；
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
        import time
        self.clock = time.monotonic   # 測試可替換
        self.last_seen = self.clock()  # 最後一次看到紅藍條的時間
        self.arena_server = None       # 進場時右上角的伺服器（離開競技場就會變回原本的伺服器）
        self.no_side = 0               # 有紅藍條但沒有隊伍欄的連續次數（不靠文字判斷等待入場）
        self.server_off = 0
        self.server_checked = -1e9
        self.outside_server = None     # 場外（沒有紅藍條）時右上角的伺服器；競技場在另一個伺服器
        self.outside_checked = -1e9
        self.nowait = 0
        self.sides = None   # 開打後讀隊伍欄的投票；讀完設回 None
        self.idle_ticks = 0
        self.my_rating = None
        self.vote = TeammateVote()
        self.last_sides = None   # 本場讀到的隊伍欄 (我方列, 敵方列)：賽後學習職業圖示用
        self.layout = L.Layout()  # 畫面版面（set_screen 設畫面大小；縮放比例從比分條量）
        self._scales = []         # 最近幾次量到的縮放比例（取中位數，避免單張誤差）
        self.scale_events = []    # 縮放比例變動（給 app 寫進 events.txt）
        self.hp = None            # 對戰中每秒的血條紀錄（survival.HpLog）；離場時回報 ("survival", 紀錄)
        self.side_names = {}      # 隊伍欄每列的名字寫法 {"left": [[寫法…] × 3], "right": [...]}
        self.mine_side = None

    def set_screen(self, w, h):
        """遊戲畫面大小（實體像素）；換解析度時呼叫，縮放比例沿用到下次量到比分條。"""
        if (w, h) != (self.layout.w, self.layout.h):
            self.layout = L.Layout(w, h, self.layout.s)

    def _update_scale(self, top_px):
        s = L.scale_from_bar_top(top_px)
        if s is None:
            return
        self._scales = (self._scales + [s])[-5:]
        med = sorted(self._scales)[len(self._scales) // 2]
        if abs(med - self.layout.s) > 0.02:
            self._set_scale(med, "比分條")

    def _set_scale(self, s, source):
        """換縮放比例：記一筆事件；等待中已找到的名字區塊作廢（下次重新找標題，用新的比例）。"""
        self.layout = L.Layout(self.layout.w, self.layout.h, s)
        self.scale_events.append(f"介面縮放 {s:.2f}（{source}）")
        if self.state == WAITING:
            self.names_region = None

    def _use_region(self, found):
        """find_names_region_scale 的結果：面板量到的比例跟目前的不同 → 改用面板的（比分條這幾次的量測作廢）。"""
        region, s = found
        if abs(s - self.layout.s) > 0.02:
            self._scales = [s]
            self._set_scale(s, "語音面板")
        return region

    def _bars(self, grab):
        """比分條在不在；在的話順便更新介面縮放比例。"""
        img = grab(L.BARS_SEARCH)
        bb = find_bars(img)
        if bb is None:
            return False
        if img is not None:
            # 比分條高度應該約 40px × 縮放比例；差太多（別的紅藍色東西）不算
            s = L.scale_from_bar_top(bb[0])
            if s is None or not (25 <= (bb[1] - bb[0]) / s <= 60):
                return False
            self._update_scale(bb[0])
        return True

    def _enter_match(self):
        self.state = IN_MATCH
        lay = self.layout
        self.sides = (SideVote(lay.slots, lay.slot_tolerance), SideVote(lay.slots, lay.slot_tolerance), [0])
        from solare import survival
        import os
        import time
        shots = os.path.join(self.debug_dir, "hp", time.strftime("%Y%m%d_%H%M%S")) if self.debug_dir else None
        self.hp = survival.HpLog(lay.s, self.clock, shots)
        self.side_names, self.mine_side = {}, None

    def _enter_waiting(self):
        self.state = WAITING
        self.vote = TeammateVote()
        self.last_sides = None
        self.names_region = None
        self.header_tries = 0
        self.empty_streak = 0
        self.reported = set()
        self.panel_done = False

    def teammates_done(self):
        """兩位隊友都已在 API 查到 → 停止讀面板（由呼叫端在驗證完後告知）。"""
        self.panel_done = True

    def take_unsaved(self):
        """對戰中途結束（關閉 overlay、關遊戲）：取出這場到目前為止的血條紀錄（沒有回傳 None），之後不會再交出同一筆。"""
        rec = self.hp.record(self.side_names, self.mine_side) if self.hp is not None and self.hp.samples else None
        self.hp = None
        return rec

    def _leave(self, ev):
        rec = self.take_unsaved()
        if rec:
            ev.append(("survival", rec))
        self.state, self.sides, self.nowait = IDLE, None, 0
        self.arena_server, self.server_off = None, 0
        ev.append(("left",))

    def _read_server(self, grab):
        try:
            return read_server(grab(self.layout.server), self.layout.ocr_scale)
        except Exception:
            return None

    def _tick_outside_server(self, grab):
        """場外每 OUTSIDE_SERVER_EVERY 秒記一次右上角伺服器（例：巴雷諾斯-3；競技場是另一個，例：馬羅尼-2）。"""
        if self.clock() - self.outside_checked < OUTSIDE_SERVER_EVERY:
            return
        self.outside_checked = self.clock()
        s = self._read_server(grab)
        if s is not None and not is_arena_server(s):     # 讀取、結算畫面還在競技場伺服器：不算場外
            self.outside_server = s

    def _still_outside(self, grab):
        """右上角不是競技場伺服器 → True（不是進場）。讀不到時不擋（交給語音面板判斷）。
        繁中用戶端看名字是不是「馬羅尼」（不看編號）；其他語言不知道競技場叫什麼，改跟場外記下的伺服器比。"""
        s = self._read_server(grab)
        if s is None:
            return False
        if arena_server_known():
            return not is_arena_server(s)
        return self.outside_server is not None and same_server(s, self.outside_server)

    def _check_server(self, grab):
        """等待／對戰中每 SERVER_EVERY 秒讀右上角伺服器。回傳 True＝已回到別的伺服器（離場）。
        第一次讀到的當作競技場伺服器；OCR 錯一個字視為同一個。"""
        if self.clock() - self.server_checked < SERVER_EVERY:
            return False
        self.server_checked = self.clock()
        try:
            s = read_server(grab(self.layout.server), self.layout.ocr_scale)
        except Exception:
            s = None
        if s is None:
            return False
        if self.arena_server is None:
            self.arena_server = s
            return False
        if same_server(s, self.arena_server):
            self.server_off = 0
            return False
        self.server_off += 1
        return self.server_off >= SERVER_OFF_CONFIRM

    def tick(self, grab):
        ev = []
        if self.state != IDLE and self._check_server(grab):
            self._leave(ev)
            return ev
        if not self._bars(grab):
            self.misses += 1
            limit = LEAVE_SECONDS_SERVER if self.arena_server else LEAVE_SECONDS
            if (self.state != IDLE and self.misses >= LEAVE_MISSES
                    and self.clock() - self.last_seen >= limit):
                self._leave(ev)
            elif self.state == IDLE:
                self._tick_my_rating(grab, ev)
                self._tick_outside_server(grab)
            return ev
        self.misses, self.last_seen = 0, self.clock()

        if self.state == IN_MATCH:
            self._tick_sides(grab, ev)
            self._tick_hp(grab)
            return ev

        waiting = is_waiting(grab(self.layout.center))
        if not waiting:
            self.nowait += 1
            lay = self.layout
            if self.state == IDLE:
                # 讀不到等待文字（其他語言的遊戲畫面、或被擋住）：改看隊伍欄。
                # 有比分條但還沒有隊伍欄＝等待入場；左右都有隊伍欄＝已開打（中途才開程式）。
                # 要左右「都」有：左邊常疊到聊天視窗，時間戳記「(20:39)」會被讀成一列
                if read_side(grab(lay.side_left), lay.side_left) and read_side(grab(lay.side_right), lay.side_right):
                    self.no_side = 0
                    if self.nowait >= IDLE_CONFIRM:
                        self._enter_match()
                    return ev
                self.no_side += 1
                if self.no_side < WAIT_CONFIRM:
                    return ev
                # 紅藍條只看顏色，場外的天空、介面偶爾也會符合：
                # 右上角還是場外的伺服器就不算；還要看得到語音面板（標題或自己的名字）才算等待入場
                if self._still_outside(grab):
                    return ev
                found = find_names_region_scale(grab(None), self.layout, self.my_nick)
                if found is None:
                    return ev
                self._enter_waiting()
                self.names_region = self._use_region(found)
                ev.append(("waiting",))
                self._tick_panel(grab, ev)
                return ev
            if self.state == WAITING and self.nowait >= START_CONFIRM:
                # 等待文字讀不到「不等於」開打（關語音頻道等操作會擋住／讀不到，實際誤判過）。
                # 要看到開打的實際證據：左右隊伍欄都出現了，才算開打。
                lay = self.layout
                lr = read_side(grab(lay.side_left), lay.side_left)
                rr = read_side(grab(lay.side_right), lay.side_right)
                if lr and rr:
                    self._enter_match()
                    left, right, _ = self.sides
                    left.add(lr)                    # 剛讀到的直接算進投票，不浪費
                    right.add(rr)
                    ev.append(("started",))
                    return ev
            if self.state == WAITING:
                self._tick_panel(grab, ev)          # 讀不到等待文字也繼續讀語音面板（其他語言）
            return ev
        self.nowait, self.no_side = 0, 0
        if self.state == IDLE:
            self._enter_waiting()
            ev.append(("waiting",))
        self._tick_panel(grab, ev)
        return ev

    def _tick_hp(self, grab):
        """每秒量一次左右隊伍欄的血條（兩小塊截圖＋數紅色像素，約幾毫秒）。"""
        if self.hp is None:
            return
        lay = self.layout
        left, right = grab(lay.side_left), grab(lay.side_right)
        if left is not None and right is not None:
            self.hp.add(left, right, lay)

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
        r = read_my_rating(grab, self.layout)
        if r is not None and r != self.my_rating:
            self.my_rating = r
            ev.append(("my_rating", r))

    def _tick_panel(self, grab, ev):
        if self.panel_done:
            return                       # 兩位隊友都查到了，不再 OCR
        if self.names_region is None:
            self.header_tries += 1
            full = grab(None)
            found = find_names_region_scale(full, self.layout, self.my_nick)
            self.names_region = self._use_region(found) if found else None
            if self.names_region is None:
                if self.header_tries == PANEL_MAX_FRAMES:
                    self._debug("panel_missing_full", full, "找不到語音面板標題")
                    ev.append(("panel_missing",))
                return
        img = grab(self.names_region)
        pos = read_names_pos(img, self.my_nick)
        names = [n for n, _, _ in pos]
        self._debug("panel", img, names)
        self.empty_streak = 0 if names else self.empty_streak + 1
        if self.empty_streak >= NAMES_EMPTY_RESET:
            self.names_region, self.empty_streak = None, 0
        self.vote.add(names, self._voice_icons(grab, pos))
        groups = self.vote.candidates()
        spellings = {s for g in groups for s in g}
        if spellings - self.reported:   # 新名字或新寫法（第一次看到就回報；錯字查不到時要能改查正確寫法）
            self.reported |= spellings
            ev.append(("teammates", groups))

    @staticmethod
    def _side_icon_fn(img, side, region):
        from solare import icons
        if img is None:
            return None
        return lambda y: icons.side_icon(img, side, y, region)

    def _voice_icons(self, grab, pos):
        """名字旁的語音面板職業圖示 {名字: 圖示}；截圖失敗就不收（不影響讀名字）。"""
        from solare import icons
        if not pos or self.names_region is None:
            return {}
        x1, y1, x2, y2 = self.names_region
        sx0, sx1 = self.layout.voice_strip(self.names_region)
        size, gap = self.layout.voice_icon
        try:
            strip = grab((sx0, y1, sx1, y2))
            if strip is None:
                return {}
            # 除錯／重建用：存下圖示帶與位置，tools/build_icon_fingerprints.py 之後可以整批重建語音面板指紋
            import json
            self._debug("vstrip", strip, json.dumps({"sx0": sx0, "sx1": sx1, "x1": x1, "x2": x2,
                                                     "pos": [list(p) for p in pos]}, ensure_ascii=False))
            return {n: icons.voice_icon(strip, sx0, sx1, yf, x1 + xf * (x2 - x1), size, gap) for n, yf, xf in pos}
        except Exception:
            return {}

    @staticmethod
    def _retry_empty(vote, img, region, rows):
        """有列還沒讀到名字：換倍率再讀一次，只補進那些空著的列。"""
        empty = vote.empty_slots(rows)
        if not empty:
            return rows
        extra = [(n, y) for n, y in read_side(img, region, SIDE_RETRY_SCALES, white=False) if vote.slot_of(y) in empty]
        return rows + extra

    def _tick_sides(self, grab, ev):
        if not self.sides:
            return
        left, right, tries = self.sides
        lay = self.layout
        li, ri = grab(lay.side_left), grab(lay.side_right)
        lr, rr = read_side(li, lay.side_left), read_side(ri, lay.side_right)
        lr, rr = self._retry_empty(left, li, lay.side_left, lr), self._retry_empty(right, ri, lay.side_right, rr)
        self._debug("left", li, [n for n, _ in lr])
        self._debug("right", ri, [n for n, _ in rr])
        left.add(lr, self._side_icon_fn(li, "left", lay.side_left))
        right.add(rr, self._side_icon_fn(ri, "right", lay.side_right))
        tries[0] += 1
        if (left.ready() and right.ready()) or tries[0] >= PANEL_MAX_FRAMES:
            # 我方不一定在左邊（看分到紅色或黑色太陽）：有自己名字的那一欄才是我方
            lr, rr = left.result(), right.result()

            def has_me(row):                       # 任一寫法像自己就算（OCR 可能讀成 QZ0XSta）
                return any(is_me(v, self.my_nick) for v in row[2])
            me_right = any(has_me(r) for r in rr) and not any(has_me(r) for r in lr)
            mine_rows, enemy_rows, mine_side = (rr, lr, "right") if me_right else (lr, rr, "left")
            mine = [r for r in mine_rows if not has_me(r)]
            me_y = next((r[1] for r in mine_rows if has_me(r)), None)   # 自己那一列（顯示自己的資訊，不查 API）
            self.last_sides = (mine_rows, enemy_rows)
            self.mine_side = mine_side
            for side, rows in (("left", lr), ("right", rr)):
                slots = [[] for _ in lay.slots]
                for r in rows:
                    k = min(range(len(lay.slots)), key=lambda i: abs(lay.slots[i] - r[1]))
                    slots[k] = list(r[2])
                self.side_names[side] = slots
            ev.append(("sides", mine, enemy_rows, mine_side, me_y))
            self.sides = None
