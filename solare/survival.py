"""存活時間：對戰中每秒量左右隊伍欄的血條（只數紅色像素，不做 OCR），推算每回合每個人倒下的時間。

隊伍欄每一列下方有一條紅色血條（100% 時約 226px 寬、8px 高，介面 100%）。
每秒截左右兩小塊（跟開場讀名字同一塊），數紅色像素 → 血量比例；連續幾秒幾乎沒有紅色＝倒下。
索拉雷回合中不會復活：倒下的人又有血＝新回合開始。
紀錄存在 cache/survival_<伺服器>.jsonl（只在本機）；複盤時用名字與時間對到 API 的那一場。
"""
import json
import os
import time
from datetime import datetime

import numpy as np

from solare import advisor as A

BAR_DY = (10, 26)       # 血條在隊伍欄列中心下方多少 px 的範圍內（介面 100%；實測約 +18）
BAR_FULL = 226          # 滿血時一列紅色像素數（介面 100%）
DEAD_FRAC = 0.08        # 血量低於這個比例當作倒下（倒下的列變灰、0%，疊在上面的聊天文字或外框仍有約 4~13px 紅色）
ALIVE_FRAC = 0.30       # 倒下的人血量回到這個比例以上：一秒內跳上來＝新回合，慢慢補上來＝其實沒倒（殘血被補回來）
NEW_ROUND_JUMP = 0.50   # 一秒內血量回升這麼多以上才算跳上來（新回合全員直接滿血）
DEAD_CONFIRM = 3        # 連續幾次（秒）才算倒下（避免單張截圖被擋住、殘血的人被當成倒下）
FIGHT_DROP = 0.10       # 回合開始後全員滿血是準備倒數：有人血量比這回合到目前為止的最高值掉超過這麼多才開始計時
                        # （看掉多少、不看絕對比例：有的列滿血也只量到 86%；一下子變 0 是畫面切換，不算開打）
MAX_GAP = 3.0           # 兩次取樣相隔超過幾秒（遊戲切到背景等）：那段不算進存活時間
SHOTS_KEEP = 5          # 每秒截圖保留最近幾場（cache/debug/hp/<開打時間>/）
MATCH_WINDOW_MIN = 10   # 紀錄結束與 API 場次時間相差幾分鐘內才對（實測差 0~6 分鐘）


def red_mask(img):
    b, g, r = (img[..., i].astype(np.int16) for i in range(3))
    return (r > 100) & (r > g * 2) & (r > b * 2)


def bar_counts(side_img, region, layout):
    """一側隊伍欄截圖 → 三列血條的紅色像素數（由上到下）。"""
    h = side_img.shape[0]
    y0 = region[1] * layout.h
    red = red_mask(side_img).sum(axis=1)
    out = []
    for slot in layout.slots:
        c = slot * layout.h - y0
        a, b = int(c + BAR_DY[0] * layout.s), int(c + BAR_DY[1] * layout.s) + 1
        rows = np.sort(red[max(0, a):min(h, b)])[::-1]
        out.append(int(rows[3]) if len(rows) > 3 else 0)   # 血條約 8 列高：取第 4 多的那列，不受零星雜訊影響
    return out


class HpLog:
    """一場的血條紀錄：每秒一筆 (秒, [左三列, 右三列] 紅色像素數)。"""

    def __init__(self, scale, clock=time.monotonic, shots_dir=None):
        self.clock, self.t0 = clock, clock()
        self.start = datetime.now()
        self.scale = scale
        self.samples = []
        self.shots_dir = shots_dir      # 設定時每秒存一張左右隊伍欄截圖（驗證用）
        if shots_dir:
            prune_shots(os.path.dirname(shots_dir), SHOTS_KEEP - 1)

    def add(self, left_img, right_img, layout):
        lay = layout
        counts = bar_counts(left_img, lay.side_left, lay) + bar_counts(right_img, lay.side_right, lay)
        t = round(self.clock() - self.t0, 1)
        self.samples.append((t, counts))
        if self.shots_dir:
            _save_shot(self.shots_dir, t, left_img, right_img)
        return counts

    def record(self, names, mine_side):
        """離場時存的一筆：names = {"left": [[寫法…] × 3], "right": [...]}（由上到下，讀不到的列是 []）。"""
        return {"start": self.start.isoformat(timespec="seconds"), "end": datetime.now().isoformat(timespec="seconds"),
                "scale": self.scale, "mine_side": mine_side, "names": names, "samples": self.samples}


def _save_shot(d, t, left, right):
    import cv2
    try:
        os.makedirs(d, exist_ok=True)
        h = max(left.shape[0], right.shape[0])
        pad = lambda im: np.pad(im, ((0, h - im.shape[0]), (0, 0), (0, 0)))
        img = np.hstack([pad(left), np.zeros((h, 8, 3), np.uint8), pad(right)])
        cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tofile(os.path.join(d, f"{t:07.1f}.jpg"))
    except (OSError, cv2.error):
        pass


def prune_shots(root, keep):
    """cache/debug/hp 底下只留最新 keep 場的截圖資料夾。"""
    import shutil
    try:
        dirs = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))
    except OSError:
        return
    for d in dirs[:max(0, len(dirs) - keep)]:
        shutil.rmtree(os.path.join(root, d), ignore_errors=True)


def analyze(samples, scale=1.0):
    """samples = [(秒, [6 個紅色像素數])] →
    {"rounds": [{"start", "len", "dead_at": [6 個倒下秒數或 None（相對回合開打）], "absent": [6 個 bool]}],
     "alive": [6], "total"}。
    6 個位置依序：左上、左中、左下、右上、右中、右下。
    只算「開打」到「有一隊三人都倒下」之間：回合開始的準備倒數（全員滿血）、回合結束後的空檔都不算；
    一直沒開打的回合（例：結算畫面）不列。開打時血條就是空的人（斷線、沒進場）absent＝True，不算倒下。"""
    if not samples:
        return {"rounds": [], "alive": [0.0] * 6, "total": 0.0}
    full = [max([BAR_FULL * scale * 0.8] + [c[i] for _, c in samples]) for i in range(6)]
    rounds, cur = [], None
    alive, total = [0.0] * 6, 0.0
    last_f = [0.0] * 6                                 # 上一筆的血量比例

    def close(r):
        if r is not None and r["start"] is not None:
            rounds.append({"start": r["start"], "len": round(r["end"] - r["start"], 1),
                           "dead_at": r["dead_at"], "absent": r["absent"]})

    def go_down(i, now):
        """確認 i 倒下（從 since 那一秒起算）；now＝存活時間已經累加到的時間點。"""
        cur["dead"][i] = True
        cur["dead_at"][i] = round(cur["since"][i] - cur["start"], 1)
        cur["down"][i] = cur["since"][i]
        alive[i] -= now - cur["since"][i]              # 倒下確認前那幾秒其實已經倒了

    def check_wipe(now):
        nonlocal total
        for side in (range(3), range(3, 6)):
            if all(cur["dead"][i] for i in side):
                # 有一隊全倒：這回合結束，到下一回合前的空檔不算；結束點往回推到最後一人實際倒下的那一秒
                end = cur["start"] + max([0.0] + [cur["dead_at"][i] for i in side if cur["dead_at"][i] is not None])
                extra = max(0.0, now - end)
                total -= extra
                for i in range(6):
                    if not cur["dead"][i]:
                        alive[i] -= extra
                cur["end"], cur["over"] = end, True
                return

    for t, counts in samples:
        f = [counts[i] / full[i] for i in range(6)]
        back = [cur is not None and cur["dead"][i] and not cur["absent"][i] and f[i] >= ALIVE_FRAC for i in range(6)]
        jump = [back[i] and f[i] - last_f[i] >= NEW_ROUND_JUMP for i in range(6)]
        if cur is not None and any(x >= ALIVE_FRAC and f[i] - last_f[i] >= NEW_ROUND_JUMP
                                   for i, x in enumerate(f) if cur["absent"][i]):
            jump.append(True)                              # 斷線的人回來、血條直接滿：也是新回合
        prev_f, last_f = last_f, f
        if cur is not None and cur["start"] is not None and not cur["over"]:
            for i in range(6):
                if back[i] and not jump[i]:            # 慢慢補上來：沒有倒下，倒下以後扣掉的存活時間補回去
                    cur["dead"][i], cur["dead_at"][i] = False, None
                    alive[i] += (cur["prev"] or t) - cur["down"][i]
            if any(jump):
                # 回合在倒下確認前就切換了（最後一人倒下後畫面馬上換掉）：已經連續 2 筆空血條的也算倒下
                for i in range(6):
                    if not cur["dead"][i] and cur["run"][i] >= DEAD_CONFIRM - 1:
                        go_down(i, cur["prev"])
                # 隊友都倒了、最後一人空血條才 1 筆就換回合：他倒下這回合才結束，也算倒下
                # （換回合前那一筆另一隊要還有人明顯有血；換畫面時血條會一起變空或快空，不算）
                gone = lambda i: cur["dead"][i] or cur["run"][i] >= 1
                for side, other in ((range(3), range(3, 6)), (range(3, 6), range(3))):
                    if all(gone(i) for i in side) and any(prev_f[i] >= ALIVE_FRAC for i in other):
                        for i in side:
                            if not cur["dead"][i]:
                                go_down(i, cur["prev"])
                check_wipe(cur["prev"])
        if cur is None or any(jump):
            close(cur)
            cur = {"start": None, "end": t, "dead_at": [None] * 6, "dead": [False] * 6, "absent": [False] * 6,
                   "since": [None] * 6, "run": [0] * 6, "prev": None, "over": False, "top": [0.0] * 6,
                   "down": [None] * 6}
        if cur["start"] is None:
            top = cur["top"] = [max(a, b) for a, b in zip(cur["top"], f)]
            if not any(DEAD_FRAC <= x < m - FIGHT_DROP for x, m in zip(f, top)):
                continue                               # 準備倒數：還沒開打
            cur["start"] = t
            for i in range(6):
                if f[i] < DEAD_FRAC:                   # 開打時血條就是空的：斷線或沒進場，不算倒下
                    cur["dead"][i] = cur["absent"][i] = True
        if cur["over"]:
            continue
        dead, since, run = cur["dead"], cur["since"], cur["run"]
        prev = cur["prev"]
        if prev is not None and t - prev <= MAX_GAP:
            dt = t - prev
            total += dt
            for i in range(6):
                if not dead[i]:
                    alive[i] += dt
        for i in range(6):
            if f[i] < DEAD_FRAC:
                since[i] = t if since[i] is None else since[i]
                run[i] += 1
                if not dead[i] and run[i] >= DEAD_CONFIRM:
                    go_down(i, t)
            else:
                since[i], run[i] = None, 0
        cur["end"], cur["prev"] = t, t
        check_wipe(t)
    close(cur)
    return {"rounds": rounds, "alive": [round(max(0.0, a), 1) for a in alive], "total": round(total, 1)}


# ---------------------------------------------------------------- 存檔與對場次
def _path():
    return os.path.join(A.CACHE_DIR, f"survival_{A.REGION}.jsonl")


def save(rec):
    os.makedirs(A.CACHE_DIR, exist_ok=True)
    with open(_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def load():
    out = []
    try:
        with open(_path(), encoding="utf-8") as f:
            for ln in f:
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def _slot_names(rec):
    """[(位置 0~5, [寫法…])]：左三列、右三列。"""
    return [(k * 3 + i, sp) for k, side in enumerate(("left", "right"))
            for i, sp in enumerate(rec.get("names", {}).get(side, [])[:3]) if sp]


def _when(m):
    return datetime.fromisoformat(m["match_date"].replace("Z", "+00:00")).astimezone().replace(tzinfo=None)


def for_match(m, records, others=()):
    """API 的一場 → {名字: {"alive": 秒, "total": 秒, "rounds": [每回合存活秒數]}}；沒有對得上的紀錄回傳 {}。
    對法：結束時間在 MATCH_WINDOW_MIN 分鐘內、名字對得上最多人的那筆；
    others＝其他場次（你的近期場次）：那筆紀錄跟其他場次時間更近時不算這場的（一筆紀錄只配一場）。"""
    from solare.session import similar
    when = _when(m)
    players = [p["user_nickname"] for p in m.get("allies", []) + m.get("enemies", [])]

    def pairs(rec):
        got = {}
        for pos, sp in _slot_names(rec):
            nick = next((n for n in players for s in sp if s.lower() == n.lower() or similar(s, n)), None)
            if nick and nick not in got:
                got[nick] = pos
        return got
    best = None
    for rec in records:
        try:
            gap = abs((datetime.fromisoformat(rec["end"]) - when).total_seconds())
        except (KeyError, ValueError):
            continue
        if gap > MATCH_WINDOW_MIN * 60:
            continue
        got = pairs(rec)
        if len(got) >= 3 and (best is None or (len(got), -gap) > (len(best[1]), -best[0])):
            best = (gap, got, rec)
    if best is None:
        return {}
    gap, got, rec = best
    end = datetime.fromisoformat(rec["end"])
    for o in others:
        if o.get("record_no") != m.get("record_no") and abs((end - _when(o)).total_seconds()) < gap:
            return {}
    res = analyze(rec["samples"], rec.get("scale", 1.0))
    return {nick: {"alive": res["alive"][pos], "total": res["total"],
                   "rounds": [round((r["dead_at"][pos] if r["dead_at"][pos] is not None else r["len"]), 1)
                              for r in res["rounds"]],
                   "order": ["-" if r.get("absent", [False] * 6)[pos] else death_order(r["dead_at"], pos)
                             for r in res["rounds"]]}
            for nick, pos in got.items()}


def death_order(dead_at, pos):
    """這回合 pos 是全場（雙方 6 人一起算）第幾個倒下（1~6，同一秒倒下算同一名）；沒倒下回傳 None。"""
    t = dead_at[pos]
    if t is None:
        return None
    return 1 + sum(1 for x in dead_at if x is not None and x < t)
