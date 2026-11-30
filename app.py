"""索拉雷進場判斷 Overlay（資料來源：Down Attack）

用法（專案根目錄）：
  .venv\\Scripts\\pythonw.exe app.py              # 讀 config.json 的 my_nick
  .venv\\Scripts\\python.exe  app.py 你的角色名     # 第一次：指定你的角色名稱（會存進 config.json）

運作：背景每秒看一次遊戲畫面（遊戲在前景才看）→ 偵測到「等待入場」自動彈出 →
讀語音面板的隊友 → 查 Down Attack → 顯示建議。開打後自動隱藏。工作列右下圖示可結束。
"""
import ctypes
import html
import json
import os
import sys

from PySide6.QtCore import QMetaObject, QObject, QPoint, QThread, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QAction, QColor, QFont, QFontMetrics, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMenu, QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget)

from solare import advisor as A
from solare import session as S

ROOT = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(ROOT, "config.json")
TICK_MS = 1000       # 平常每秒一次：只截比分條一小塊（約 1ms）
TICK_FAST_MS = 400   # 等待入場、還沒查到兩位隊友時：每 0.4 秒讀一次語音面板（約 100ms／次，只持續到查到為止）
HIDE_AFTER_START_MS = 5000
WDA_EXCLUDEFROMCAPTURE = 0x11
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
# overlay 預設不出現在截圖裡（才不會擋住偵測）。config.json 設 "show_in_screenshot": true 可暫時關閉，
# 方便截圖回報畫面問題（PrintScreen、剪取工具也會受這個設定影響）。
EXCLUDE_FROM_CAPTURE = True


def apply_capture_exclusion(widget):
    if EXCLUDE_FROM_CAPTURE:
        ctypes.windll.user32.SetWindowDisplayAffinity(int(widget.winId()), WDA_EXCLUDEFROMCAPTURE)


def load_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- 背景工作
class Worker(QObject):
    """偵測與 API 都在這條執行緒依序執行（advisor 的限速不是執行緒安全）。"""
    status = Signal(str)
    waiting = Signal()
    mates_ready = Signal(list, list, str)   # 隊友、分數、錯誤訊息（空字串 = 無）
    mate_updated = Signal(int, dict, object)
    started = Signal()
    sides_ready = Signal(list, list, tuple, str)  # 我方、敵方 [(資料, 分數, y)]、遊戲畫面位置、我方在哪邊
    my_rating = Signal(int)                  # 從遊戲內索拉雷面板讀到的自己分數
    match_summary = Signal(dict)             # 每場結束：API 查詢次數與剩餘額度
    profile_updated = Signal(dict)           # 每場結束後重算的個人檔案（相性）
    game_focus = Signal(bool)                # 遊戲是否在前景（畫布跟著顯示／隱藏）
    left = Signal()

    # 離場後重算相性：馬上試一次，API 還沒出現新場次就依序隔 1、2、5、10、20 分鐘再試（實測延遲可能很久）
    REFRESH_BACKOFF = (60, 120, 300, 600, 1200)
    REFRESH_TRIES = len(REFRESH_BACKOFF) + 1

    def __init__(self, my_nick, profile):
        super().__init__()
        self.my_nick = my_nick
        self.profile = profile
        self.hwnd = None
        self.known = []   # 本場已查過的玩家 [(資料, 分數)]，開打後沿用
        self.aliases = {}  # 本場使用者手動改正的名字 {OCR 讀到的錯字: 改正後的名字}
        self.refresh_tries = 0
        self.next_refresh = 0.0
        self.game_focus_last = None

    @Slot()
    def start(self):
        # Qt 建好後才載入（capture 會設 DPI，要在 QApplication 之後）
        from solare import capture, detector
        # 除錯：每次讀名字的截圖與 OCR 結果存到 cache/debug（診斷讀錯用，每場只有幾張小圖）
        self.cap = capture
        self.tracker = detector.MatchTracker(self.my_nick, debug_dir=os.path.join(A.CACHE_DIR, "debug"))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(TICK_MS)

    @Slot()
    def stop(self):
        """結束前在本執行緒停掉計時器（跨執行緒停止 Qt 計時器會出警告）。"""
        if getattr(self, "timer", None):
            self.timer.stop()
            self.timer.deleteLater()
            self.timer = None

    def _maybe_refresh(self):
        """離場後重算相性：只在場外做，API 還沒有新場次就依 REFRESH_BACKOFF 間隔再試。"""
        import time
        if not self.refresh_tries or time.time() < self.next_refresh or self.tracker.state != "idle":
            return
        new, err = None, ""
        A.set_deadline(30)
        try:
            new = S.refresh_profile(self.profile)
        except A.AdvisorError as e:
            err = str(e)
        finally:
            A.set_deadline(None)
        # 這些請求另外記，不算進下一場的查詢次數
        S.log_decision({"type": "profile_refresh", "updated": bool(new), "error": err, **A.take_stats()})
        if new:
            self.profile, self.refresh_tries = new, 0
            self.profile_updated.emit(new)
            if new.get("rating"):
                self.my_rating.emit(int(new["rating"]))
            self.status.emit("相性已依最新場次更新")
        else:
            self.refresh_tries -= 1
            if self.refresh_tries:
                waited = self.REFRESH_TRIES - self.refresh_tries - 1     # 已重試幾次
                self.next_refresh = time.time() + self.REFRESH_BACKOFF[waited]

    def _log_event(self, text):
        """狀態變化記錄（cache/debug/events.txt），診斷「畫布沒消失」之類的問題。"""
        import time
        try:
            os.makedirs(os.path.join(A.CACHE_DIR, "debug"), exist_ok=True)
            with open(os.path.join(A.CACHE_DIR, "debug", "events.txt"), "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{self.tracker.state}\t{text}\n")
        except OSError:
            pass

    def _game_closed(self):
        """遊戲視窗被關掉。使用者的退出方式就是直接關遊戲：等待中或比賽中關掉 → 當成離場（記為退／結束本場），
        狀態重設，下次開遊戲進場從頭開始（不然狀態會卡在等待中，下一場不會重設）。"""
        self.hwnd = None
        if self.tracker.state == "idle":
            return
        self._log_event("遊戲關閉 → 視為離場")
        self.tracker.state, self.tracker.sides, self.tracker.misses = "idle", None, 0
        self.known = []
        stats = A.take_stats()
        S.log_decision({"type": "match_summary", **stats})
        self.match_summary.emit(stats)
        self.left.emit()
        self.refresh_tries, self.next_refresh = self.REFRESH_TRIES, 0.0

    def _adjust_tick(self):
        """等待入場、還沒查到兩位隊友時加快偵測（還沒開打，不怕延遲；名字越早讀到越早查）；其餘每秒一次。"""
        fast = self.tracker.state == "waiting" and not getattr(self.tracker, "panel_done", True)
        want = TICK_FAST_MS if fast else TICK_MS
        if self.timer.interval() != want:
            self.timer.setInterval(want)

    @Slot()
    def tick(self):
        self._maybe_refresh()   # 不需要遊戲在前景
        cap = self.cap
        if self.hwnd and not cap.is_window_alive(self.hwnd):
            self._game_closed()
        if not cap.is_window_alive(self.hwnd):
            self.hwnd = cap.find_bdo_window()
        usable = cap.is_usable(self.hwnd)
        if usable != self.game_focus_last:       # 遊戲切到前景／背景：畫布跟著顯示／隱藏
            self.game_focus_last = usable
            self.game_focus.emit(usable)
            self._log_event("遊戲在前景" if usable else "遊戲不在前景（暫停偵測、隱藏畫布）")
        if not usable:
            return

        def grab(region):
            return cap.screenshot(self.hwnd, region)

        try:
            events = self.tracker.tick(grab)
        except Exception as e:  # 視窗剛關閉、截圖失敗等：下次再試
            self.status.emit(f"偵測錯誤：{e}")
            self.hwnd = None
            return
        self._adjust_tick()
        for ev in events:
            kind = ev[0]
            if kind != "my_rating":
                self._log_event(kind)
            if kind == "waiting":
                self.known, self.aliases = [], {}
                self.waiting.emit()
                self.status.emit("讀取隊友名字中…")
            elif kind == "teammates":
                self._resolve(ev[1])
            elif kind == "panel_missing":
                self.status.emit("找不到語音面板（索拉雷競技場），可手動輸入隊友名字")
            elif kind == "started":
                self.started.emit()
            elif kind == "sides":
                self._resolve_sides(ev[1], ev[2], ev[3])
            elif kind == "left":
                self.known = []
                stats = A.take_stats()          # 本場 API 查詢次數（上一場結束到現在）
                S.log_decision({"type": "match_summary", **stats})
                self.match_summary.emit(stats)
                self.left.emit()
                self.refresh_tries, self.next_refresh = self.REFRESH_TRIES, 0.0   # 下一次 tick 就重算相性
            elif kind == "my_rating":
                self.my_rating.emit(ev[1])

    def _resolve_sides(self, mine_rows, enemy_rows, mine_side):
        A.set_deadline(40)

        def side(rows):
            try:
                return S.resolve_side(rows, self.known, self.status.emit)
            except A.AdvisorError as e:
                self.status.emit(f"查詢失敗：{e}")
                # 查詢失敗也至少顯示名字，標上查詢失敗（不要整張卡消失）
                return [({**S.card_from_matches(n, []), "verified": False, "failed": True}, None, y)
                        for n, y, _ in rows]
        try:
            mine, enemy = side(mine_rows), side(enemy_rows)
        finally:
            A.set_deadline(None)
        try:
            geom = tuple(self.cap.client_rect_screen(self.hwnd))
        except Exception:
            return
        self.sides_ready.emit(mine, enemy, geom, mine_side)

    def _resolve(self, candidates):
        """名字一出現就呼叫（隊友陸續進頻道會呼叫多次；查過的沿用 self.known）。
        candidates = [[寫法…], …]（每組一人，最可能的寫法在前）。每人通常只要 1 次 /players 請求，
        查不到才試第二種寫法（最多 2 次）；兩位都查到就不再查。自己的分數不查 API。"""
        mates, ratings, err = [], [], ""
        candidates = S.apply_aliases(candidates, self.aliases)   # 手動改正過的名字不會被 OCR 錯字蓋回去
        A.set_deadline(30)
        try:
            mates, ratings = S.resolve_teammates(candidates, self.known, progress=self.status.emit)
            if sum(1 for m in mates if m.get("verified")) == 2:
                self.tracker.teammates_done()   # 兩位都查到 → 停止讀面板
        except A.AdvisorError as e:
            err = str(e)
            if not mates:
                for g in candidates[:2]:  # API 失敗：至少把名字（每組最可能的寫法）顯示出來
                    mates.append({**S.card_from_matches(g[0], []), "verified": False})
                    ratings.append(None)
        finally:
            A.set_deadline(None)
        self.mates_ready.emit(mates, ratings, err)

    @Slot(int, str, str)
    def refetch(self, idx, old, nick):
        """使用者手動改名：記下「錯字 → 改正」，之後 OCR 再讀到錯字一律換成改正的名字。"""
        if old and old != "?":
            self.aliases[old] = nick
        self._log_event(f"手動查詢 第{idx + 1}位：{old} → {nick}")
        A.set_deadline(20)
        try:
            t, r = S.lookup(nick, self.known, self.status.emit)   # 查過就沿用，不重複查
            self.mate_updated.emit(idx, t, r)
            verified = {m["nick"] for m, _ in self.known if m.get("verified")}
            if len(verified) >= 2:
                self.tracker.teammates_done()
        except A.AdvisorError as e:
            self.status.emit(f"查詢 {nick} 失敗：{e}")
        finally:
            A.set_deadline(None)


# ---------------------------------------------------------------- 畫面
# 職業選單分兩個：先選職業、再選覺醒／繼承（單一型態職業的第二個選單停用）
CLASS_ITEMS = [("職業未知", None)] + [(A.CLASS_NAMES[c], c) for c in sorted(A.CLASS_NAMES)]
BRANCH_ITEMS = [("覺醒", A.AWAKENING), ("繼承", A.SUCCESSION)]


def set_combo(combo, value):
    """依 userData 選到對應項目，不觸發 changed 訊號。"""
    combo.blockSignals(True)
    combo.setCurrentIndex(max(0, combo.findData(value)))
    combo.blockSignals(False)

STYLE = """
QWidget#panel { background: rgb(18, 20, 26); border: 1px solid #3a3f4b; }
QLabel { color: #e6e6e6; font-size: 13px; }
QLabel#verdict { font-size: 22px; font-weight: bold; padding: 2px 0; }
QLabel#reason { color: #c8c8c8; }
QLabel#footer { color: #8a8f99; font-size: 11px; }
QLineEdit, QComboBox { background: #262a33; color: #e6e6e6; border: 1px solid #3a3f4b;
                       border-radius: 3px; padding: 1px 4px; font-size: 13px; }
QPushButton { background: #262a33; color: #e6e6e6; border: 1px solid #3a3f4b;
              border-radius: 3px; padding: 1px 6px; font-size: 12px; }
"""
VERDICT_STYLE = {
    "打": ("建議：打", "#4cc26b"),
    "退出": ("⚠ 勝率偏低：建議退", "#e5534b"),
    None: ("資料不足，自行判斷", "#9aa0a6"),
}


class Overlay(QWidget):
    refetch = Signal(int, str, str)   # 位置、原本的名字（OCR 讀到的）、改正後的名字

    def __init__(self, cfg, profile):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.cfg, self.profile = cfg, profile
        self.mates, self.ratings, self.err = [], [], ""
        self.manual_class = {}     # 本場手動選的職業 {名字: (職業, 分支) 或 None}
        self.entry = None          # 本場判斷紀錄（開打或離場時寫入）
        self.deciding = False      # 只有「等待入場」期間才登記判斷（賽後重算相性／讀到分數不可產生紀錄）
        # 不用半透明背景：半透明（layered）視窗可能讓中文輸入法無法輸入，主面板要能打字
        self.setAttribute(Qt.WA_StyledBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)  # 彈出時不搶遊戲焦點
        self.setStyleSheet(STYLE)

        panel = QWidget(self)
        panel.setObjectName("panel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(panel)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(12, 8, 12, 8)

        self.verdict = QLabel(objectName="verdict")
        self.reasons = QLabel(objectName="reason")
        self.reasons.setTextFormat(Qt.RichText)
        self.reasons.setWordWrap(True)
        lay.addWidget(self.verdict)
        lay.addWidget(self.reasons)

        grid = QGridLayout()
        self.rows = []
        self.black_btns = []
        self.blacklist = cfg.setdefault("blacklist", [])   # 存在 config.json，重開程式也保留
        for i in range(2):
            name = QLineEdit()
            name.setFixedWidth(130)
            name.setPlaceholderText("輸入名字按 Enter")
            # 只有按 Enter 才查詢（離開輸入框不送出，避免遊戲移動鍵 WASD 誤打進來被當成名字查）
            name.returnPressed.connect(lambda i=i: self._name_edited(i))
            cls = QComboBox()                       # 第一層：職業
            for label, code in CLASS_ITEMS:
                cls.addItem(label, code)
            cls.setMaxVisibleItems(16)
            br = QComboBox()                        # 第二層：覺醒／繼承
            for label, code in BRANCH_ITEMS:
                br.addItem(label, code)
            br.setEnabled(False)
            cls.currentIndexChanged.connect(lambda _, i=i: self._class_edited(i))
            br.currentIndexChanged.connect(lambda _, i=i: self._class_edited(i))
            info = QLabel()
            grab = QLabel()
            grid.addWidget(name, i, 0)
            grid.addWidget(cls, i, 1)
            grid.addWidget(br, i, 2)
            grid.addWidget(grab, i, 3)
            grid.addWidget(info, i, 4)
            black = QPushButton("標雷")             # 黑名單：標記過的人再當隊友就直接建議退
            black.setFixedWidth(56)
            black.setCursor(Qt.PointingHandCursor)
            black.clicked.connect(lambda _=False, i=i: self._toggle_black(i))
            grid.addWidget(black, i, 5)
            self.black_btns.append(black)
            self.rows.append((name, cls, br, grab, info))
        lay.addLayout(grid)

        foot = QHBoxLayout()
        self.status = QLabel(objectName="footer")
        foot.addWidget(self.status, 1)
        foot.addWidget(QLabel("資料來源：Down Attack", objectName="footer"))
        lay.addLayout(foot)

        self.hide_timer = QTimer(self, singleShot=True, timeout=lambda: self.set_shown(False))
        self.shown = False
        self._drag = None
        self.setMinimumWidth(460)
        pos = cfg.get("pos")
        if pos:
            self.move(*pos)

    # --- 視窗行為：可拖曳、不出現在截圖裡（不然會擋住偵測區域）
    def showEvent(self, e):
        super().showEvent(e)
        apply_capture_exclusion(self)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self.cfg["pos"] = [self.x(), self.y()]
            save_config(self.cfg)

    # --- 事件
    @Slot()
    def on_waiting(self):
        self.hide_timer.stop()
        self._finish_entry("退")  # 上一場若沒開打就離場，視為退出（保險；正常在 on_left 已寫）
        self.deciding = True
        self.mates, self.ratings, self.err = [], [], ""
        self.manual_class = {}
        self.verdict.setText("進場：讀取隊友中…")
        self.verdict.setStyleSheet("color: #9aa0a6;")
        self.reasons.setText("")
        for name, cls, br, grab, info in self.rows:
            name.setText("")
            set_combo(cls, None)
            br.blockSignals(True)
            br.setCurrentIndex(-1)
            br.blockSignals(False)
            br.setEnabled(False)
            grab.setText("")
            info.setText("")
        self.set_shown(True)

    @Slot(str)
    def on_status(self, msg):
        self.status.setText(msg)

    @Slot(dict)
    def on_profile(self, p):
        """每場結束後重算的相性；下一場判斷直接使用。"""
        self.profile = p
        self.recompute()

    @Slot(int)
    def on_my_rating(self, r):
        """存進 config.json，重開程式也保留。"""
        self.cfg["my_rating"] = r
        save_config(self.cfg)
        self.recompute()

    @Slot(list, list, str)
    def on_mates(self, mates, ratings, err):
        mates, ratings = list(mates), list(ratings)
        while len(mates) < 2:
            mates.append({"nick": "?", "class": None, "branch": None, "recent_wr": None,
                          "recent_n": 0, "verified": False})
            ratings.append(None)
        for k, m in enumerate(mates):          # 使用者手動選過的職業不要被蓋掉
            if m["nick"] in self.manual_class:
                c = self.manual_class[m["nick"]]
                mates[k] = {**m, "class": c[0] if c else None, "branch": c[1] if c else None,
                            "class_manual": True}
        self.mates, self.ratings, self.err = mates, ratings, err
        self.status.setText(err or "完成")
        self.recompute()

    @Slot(int, dict, object)
    def on_mate_updated(self, idx, t, rating):
        self._ensure_mates()
        self.mates[idx], self.ratings[idx] = t, rating
        self.status.setText(f"已更新 {t['nick']}" if t.get("verified") else f"查無此人：{t['nick']}")
        self.recompute()

    @Slot()
    def on_started(self):
        self._finish_entry("打")
        self.hide_timer.start(HIDE_AFTER_START_MS)

    @Slot()
    def on_left(self):
        self._finish_entry("退")
        self.set_shown(False)

    def set_shown(self, visible):
        """顯示／隱藏主面板。用 Windows 的 ShowWindowAsync（只排進佇列、立即返回），
        不用 Qt 的 show()/hide()：後者會同步等其他執行緒回應，和偵測執行緒死結過。
        Qt 的 show() 只在程式啟動、偵測執行緒還沒開始前呼叫一次（見 main）。"""
        self.shown = visible
        ctypes.windll.user32.ShowWindowAsync(int(self.winId()), SW_SHOWNOACTIVATE if visible else SW_HIDE)

    def _finish_entry(self, outcome):
        if self.entry:
            S.log_decision({**self.entry, "outcome": outcome})
            self.entry = None
        self.deciding = False   # 開打或離場後，之後的重算（賽後相性更新、讀到新分數）不再產生紀錄

    # --- 手動修正（OCR 還沒讀到任何隊友時也要能用）
    def _ensure_mates(self):
        while len(self.mates) < 2:
            self.mates.append(dict(S.PLACEHOLDER))
            self.ratings.append(None)

    def _name_edited(self, i):
        nick = self.rows[i][0].text().strip()
        self._ensure_mates()
        if nick and nick != self.mates[i]["nick"]:
            self.status.setText(f"重新查詢 {nick}…")
            self.refetch.emit(i, self.mates[i]["nick"], nick)
        self.return_focus_to_game()

    def return_focus_to_game(self):
        """按下 Enter 後把鍵盤焦點還給遊戲，之後的移動鍵不會再打進輸入框。"""
        self.rows[0][0].clearFocus()
        self.rows[1][0].clearFocus()
        try:
            from solare import capture
            h = capture.find_bdo_window()
            if h:
                ctypes.windll.user32.SetForegroundWindow(h)
        except Exception:
            pass

    def _toggle_black(self, i):
        """標雷／取消雷：加入或移出黑名單，立即重算。"""
        self._ensure_mates()
        nick = self.mates[i]["nick"]
        if not nick or nick == "?":
            self.status.setText("這一列還沒有名字，無法標記")
            return
        hit = [b for b in self.blacklist if S.is_blacklisted(nick, [b])]
        if hit:
            for b in hit:
                self.blacklist.remove(b)
            self.status.setText(f"已從黑名單移除：{nick}")
        else:
            self.blacklist.append(nick)
            self.status.setText(f"已加入黑名單：{nick}")
        save_config(self.cfg)
        self.recompute()

    def _class_edited(self, i):
        self._ensure_mates()
        _, cls, br, _, _ = self.rows[i]
        c = cls.currentData()
        if c is None:
            choice = None
        elif c in A.SINGLE_FORM:                      # 單一型態：分支固定
            choice = (c, A.SINGLE_FORM[c])
        else:
            if br.currentIndex() < 0:                 # 從未知／單一型態換過來：預設覺醒
                set_combo(br, A.AWAKENING)
            choice = (c, br.currentData())
        self.mates[i]["class"], self.mates[i]["branch"] = choice if choice else (None, None)
        self.mates[i]["class_manual"] = True
        self.manual_class[self.mates[i]["nick"]] = choice   # 第二位隊友出現、名單重整時保留
        self.recompute()

    # --- 重算並畫出來（decide 是純計算，不打 API）
    def recompute(self):
        if not self.mates:
            return
        if all(not m.get("verified") and m["class"] is None for m in self.mates):
            verdict, log = None, ["兩位隊友都查不到資料"]
        else:
            # 自己的分數：遊戲內索拉雷面板讀到的值優先，沒有才用個人檔案存的（不另外查 API）
            verdict, log = S.evaluate(self.profile, self.cfg.get("my_rating"), self.mates, self.ratings,
                                      self.blacklist)
        text, color = VERDICT_STYLE[verdict]
        if verdict is not None and any(m["nick"] == "?" for m in self.mates):
            text = "（暫定）" + text            # 先依已出現的隊友判斷，第二位出現後會更新
            log = log + ["等待另一位隊友出現…"]
        self.verdict.setText(text)
        self.verdict.setStyleSheet(f"color: {color};")
        lines = [html.escape(x) for x in log]
        if self.err:                          # 查詢失敗要看得到，不然只會看到「查無此人」
            lines.insert(0, f"<span style='color:#e5534b'><b>⚠ 查詢失敗：{html.escape(self.err)}</b></span>")
        self.reasons.setText("<br>".join(lines))

        for (name, cls, br, grab, info), m, r in zip(self.rows, self.mates, self.ratings):
            if not name.hasFocus():            # 使用者正在輸入時不要覆蓋
                name.setText(m["nick"])
            set_combo(cls, m["class"])
            has_branch = m["class"] is not None and m["class"] not in A.SINGLE_FORM
            br.setEnabled(has_branch)
            if has_branch:
                set_combo(br, m["branch"])
            else:                              # 職業未知或單一型態：分支顯示空白
                br.blockSignals(True)
                br.setCurrentIndex(-1)
                br.blockSignals(False)
            badge, color = grab_badge(m)
            grab.setText(badge)
            grab.setStyleSheet(f"color: {color}; font-weight: bold;")
            parts = [f"{r}分" if r is not None else "分數?"]
            if m.get("share") is not None and not m.get("class_manual"):
                parts.append(f"常用{m['share']:.0%}")
            if m.get("class_wr") is not None and not m.get("class_manual"):
                parts.append(f"該職 {m['class_wr']:.0%}({m['class_n']}場)")
            if m["recent_wr"] is not None:
                parts.append(f"近{m['recent_n']}場 {m['recent_wr']:.0%}")
            if not m.get("verified"):
                parts.append("查無此人(可改名)")
            info.setText("  ".join(parts))
        for k, btn in enumerate(self.black_btns):   # 黑名單按鈕：已標記的顯示紅色「取消雷」
            black = k < len(self.mates) and S.is_blacklisted(self.mates[k]["nick"], self.blacklist)
            btn.setText("取消雷" if black else "標雷")
            btn.setStyleSheet("color:#ffffff; background:#b8322c;" if black else "")
        # 原因行數會變，先讓版面重算再縮放，否則文字會疊在一起
        for w in (self.reasons, *[r[4] for r in self.rows]):
            w.updateGeometry()
        self.layout().activate()
        self.resize(self.sizeHint())

        if not self.deciding:     # 賽後才重算（相性更新、讀到新分數）：只更新畫面，不登記判斷
            return
        self.entry = {"mates": [{k: m.get(k) for k in ("nick", "class", "branch", "recent_wr",
                                                       "recent_n", "verified", "class_manual")}
                                for m in self.mates],
                      "ratings": self.ratings,
                      "my_rating": self.cfg.get("my_rating", self.profile.get("rating")),
                      "verdict": verdict, "reasons": log}


def grab_badge(card):
    """抓技標示：GRAB 表是整數時顯示招數，只有 True/False 時顯示有無。"""
    if card["class"] is None:
        return "職業?", "#9aa0a6"
    n = A.grab_count(card["class"], card["branch"])
    if not n:
        return "無抓", "#e5534b"
    return f"抓×{n}", "#4cc26b"


WHITE, GREY, RED = "#f2f2f2", "#b8bcc4", "#ff6b63"


def card_segments(card, rating, black=False):
    """血條旁一行的文字片段 [(文字, 顏色, 粗體)]：分數、職業(常用比例)、抓技數、該職業近期勝率。
    black：黑名單裡的人，最前面標紅色「雷」。"""
    cls = A.class_label(card["class"], card["branch"]) if card["class"] is not None else "職業?"
    badge, color = grab_badge(card)
    seg = [("雷 ", RED, True)] if black else []
    if not card.get("verified"):   # 名字遊戲隊伍欄就有；只有查不到時才顯示，方便看出是哪個名字出問題
        seg.append((card["nick"] + " ", GREY, False))
    seg.append((f"{rating}" if rating is not None else "分數?", WHITE, True))
    seg.append(("  " + cls, WHITE, False))
    if card.get("share") is not None and card["share"] < 1:
        seg.append((f"{card['share']:.0%}", GREY, False))
    if card["class"] is not None:          # 職業未知時抓技也未知，不重複顯示「職業?」
        seg.append(("  " + badge, color, True))
    if card.get("class_wr") is not None:
        seg.append((f"  該職{card['class_wr']:.0%}({card['class_n']})", WHITE, False))
    elif card.get("failed"):
        seg.append(("  查詢失敗", RED, False))
    elif not card.get("verified"):
        seg.append(("  查無紀錄", GREY, False))
    return seg


class GameCanvas(QWidget):
    """像 Epic Pen 一樣的透明畫布：一個視窗剛好蓋住遊戲畫面，滑鼠點穿、拖不動、不出現在截圖裡。
    開打後把雙方資訊直接畫在各自血條旁：半透明深色底條緊貼血條外緣，高度對齊那一列。"""
    # 遊戲隊伍欄三列血條的固定高度（2560x1369 樣本量測）；OCR 位置貼齊到最近的一列
    SLOTS = (0.4497, 0.5060, 0.5624)
    EDGE_LEFT, EDGE_RIGHT = 0.123, 0.878   # 左欄右緣／右欄左緣（比例，樣本量測）
    FONT = 0.0105                          # 字高（相對遊戲畫面高）；2560x1369 約 14px
    STRIP_H = 0.030                        # 底條高度（相對遊戲畫面高）
    STRIP_ALPHA = 150                      # 底條透明度（0 透明～255 不透明）

    @classmethod
    def snap(cls, yc):
        best = min(cls.SLOTS, key=lambda s: abs(s - yc))
        return best if abs(best - yc) < 0.025 else yc

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.rows = []      # [(side, y比例, 片段)]
        self.focused = True
        self.blacklist = []  # main() 會換成和主面板共用的黑名單（config.json）

    def showEvent(self, e):
        super().showEvent(e)
        apply_capture_exclusion(self)

    def show_teams(self, left_cards, right_cards, geom):
        """geom = 遊戲畫面 (x, y, w, h) 實體像素；cards = [(資料, 分數, y比例)]。
        注意：畫布在程式啟動時顯示一次後就不再 show()/hide()（會和偵測執行緒死結，實際發生過），
        要出現或消失都只改內容再 update()（非同步重畫）。"""
        gx, gy, cw, ch = geom
        dpr = (QApplication.screenAt(QPoint(int(gx), int(gy))) or QApplication.primaryScreen()).devicePixelRatio()
        rect = (int(gx / dpr), int(gy / dpr), int(cw / dpr), int(ch / dpr))
        if self.geometry().getRect() != rect:          # 遊戲視窗沒移動就不動視窗
            self.setGeometry(*rect)
        def segs(c, r):
            return card_segments(c, r, S.is_blacklisted(c["nick"], self.blacklist))
        self.rows = [("left", self.snap(y), segs(c, r)) for c, r, y in left_cards] + \
                    [("right", self.snap(y), segs(c, r)) for c, r, y in right_cards]
        self.focused = True
        self.update()

    def paintEvent(self, e):
        if not self.rows or not self.focused:   # 沒資料或遊戲不在前景：畫空白（＝看不到）
            return
        W, H = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        font = QFont(self.font())
        font.setPixelSize(max(10, int(self.FONT * H)))
        bold = QFont(font)
        bold.setBold(True)
        fm, fmb = QFontMetrics(font), QFontMetrics(bold)
        pad, strip_h = int(0.4 * font.pixelSize()), int(self.STRIP_H * H)
        for side, y, segs in self.rows:
            text_w = sum((fmb if b else fm).horizontalAdvance(t) for t, _, b in segs)
            w = text_w + pad * 2
            x = int(self.EDGE_LEFT * W) if side == "left" else int(self.EDGE_RIGHT * W) - w
            top = int(y * H - strip_h / 2)
            # 半透明底條：靠血條那側直角緊貼，外側圓角
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(10, 12, 16, self.STRIP_ALPHA))
            p.drawRoundedRect(x, top, w, strip_h, strip_h / 3, strip_h / 3)
            edge = x if side == "left" else x + w - strip_h // 3
            p.drawRect(edge, top, strip_h // 3, strip_h)
            # 文字
            tx, base = x + pad, top + (strip_h + fm.ascent() - fm.descent()) / 2
            for t, color, b in segs:
                p.setFont(bold if b else font)
                p.setPen(QColor(color))
                p.drawText(int(tx), int(base), t)
                tx += (fmb if b else fm).horizontalAdvance(t)
        p.end()

    @Slot(list, list, tuple, str)
    def on_sides(self, mine, enemy, geom, mine_side):
        """偵測執行緒讀完雙方隊伍欄後呼叫。必須是本物件（主執行緒）的 slot，Qt 才會排到主執行緒執行；
        之前接成一般函式，結果在偵測執行緒裡動視窗 → 卡死、資訊沒顯示（實際發生過）。
        我方不一定在左邊：資訊畫在各自隊伍欄的血條旁。"""
        left_cards, right_cards = (mine, enemy) if mine_side == "left" else (enemy, mine)
        self.show_teams(left_cards, right_cards, geom)

    @Slot()
    def clear(self):
        self.rows = []
        self.update()

    @Slot(bool)
    def set_game_focus(self, focused):
        """遊戲切到背景時畫空白（不蓋住其他視窗；畫布本身透明且滑鼠點穿）；回到遊戲再畫回來。"""
        self.focused = focused
        self.update()


def summary_text(s):
    """每場結束的查詢次數通知。"""
    parts = [f"本場查詢 Down Attack {s['requests']} 次"]
    if s["throttled"]:
        parts.append(f"（其中 {s['throttled']} 次被限速重試）")
    left = []
    if s["minute_remaining"] is not None:
        left.append(f"本分鐘剩 {s['minute_remaining']}")
    if s["daily_remaining"] is not None:
        left.append(f"今日剩 {s['daily_remaining']}")
    if left:
        parts.append("\n" + "、".join(left) + " 次")
    return "".join(parts)


class TrayNotifier(QObject):
    """每場結束的查詢次數通知。做成主執行緒物件的 slot，偵測執行緒的訊號才會排到主執行緒執行。"""

    def __init__(self, tray):
        super().__init__()
        self.tray = tray

    @Slot(dict)
    def on_summary(self, s):
        self.tray.showMessage("索拉雷 Overlay：本場結束", summary_text(s), QSystemTrayIcon.Information, 8000)


def make_tray(app, overlay, canvas):
    pm = QPixmap(32, 32)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setBrush(QColor("#e5a00d"))
    p.setPen(Qt.NoPen)
    p.drawEllipse(4, 4, 24, 24)
    p.end()
    tray = QSystemTrayIcon(QIcon(pm), app)
    tray.setToolTip("索拉雷 Overlay（監看中）")
    menu = QMenu()
    menu.addAction(QAction("顯示／隱藏", menu, triggered=lambda: overlay.set_shown(not overlay.shown)))
    menu.addAction(QAction("清除畫布（血條旁資訊）", menu, triggered=canvas.clear))
    menu.addAction(QAction("結束", menu, triggered=app.quit))
    tray.setContextMenu(menu)
    tray.show()
    return tray


class _QuitBridge(QObject):
    """讓背景執行緒（讀 cmd 輸入）安全地通知主執行緒結束。"""
    request = Signal()


def install_console_quit(app):
    """cmd 視窗結束方式：Ctrl+C，或輸入 q 再按 Enter。用 pythonw 啟動（沒有 cmd）時自動略過。"""
    import signal
    import threading

    # Ctrl+C：Qt 事件迴圈執行中 Python 收不到訊號，用計時器定期把控制權交回 Python
    signal.signal(signal.SIGINT, lambda *a: app.quit())
    app._sig_timer = QTimer(interval=300, timeout=lambda: None)
    app._sig_timer.start()

    if sys.stdin is None:
        return
    bridge = _QuitBridge()
    bridge.request.connect(app.quit)
    app._quit_bridge = bridge

    def watch():
        for line in sys.stdin:
            if line.strip().lower() in ("q", "quit", "exit"):
                bridge.request.emit()
                return
    threading.Thread(target=watch, daemon=True).start()
    print("索拉雷 Overlay 監看中…  結束：按 Ctrl+C，或輸入 q 再按 Enter", flush=True)


def main():
    cfg = load_config()
    if len(sys.argv) > 1:
        cfg["my_nick"] = sys.argv[1]
        save_config(cfg)
    nick = cfg.get("my_nick")
    global EXCLUDE_FROM_CAPTURE
    EXCLUDE_FROM_CAPTURE = not cfg.get("show_in_screenshot", False)
    if not nick:
        sys.exit("第一次使用請指定角色名稱：python app.py <你的角色名稱>")

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Microsoft JhengHei UI", 10))
    try:
        profile = A.load_profile(nick)
    except A.AdvisorError as e:
        sys.exit(str(e))

    overlay = Overlay(cfg, profile)
    thread = QThread()
    worker = Worker(nick, profile)
    worker.moveToThread(thread)
    thread.started.connect(worker.start)
    worker.status.connect(overlay.on_status)
    worker.waiting.connect(overlay.on_waiting)
    worker.mates_ready.connect(overlay.on_mates)
    worker.my_rating.connect(overlay.on_my_rating)
    worker.profile_updated.connect(overlay.on_profile)
    worker.mate_updated.connect(overlay.on_mate_updated)
    worker.started.connect(overlay.on_started)
    worker.left.connect(overlay.on_left)
    canvas = GameCanvas()   # 唯一一張透明畫布，蓋在遊戲畫面上（像 Epic Pen）
    canvas.blacklist = overlay.blacklist    # 同一份黑名單：主面板標記後，血條旁也會標「雷」
    # 注意：偵測執行緒的訊號一律接到主執行緒物件的 slot（不可接一般函式／lambda，
    # 否則會在偵測執行緒裡操作視窗而卡死）
    worker.sides_ready.connect(canvas.on_sides)
    worker.left.connect(canvas.clear)
    worker.waiting.connect(canvas.clear)
    worker.game_focus.connect(canvas.set_game_focus)
    overlay.refetch.connect(worker.refetch)
    tray = make_tray(app, overlay, canvas)  # 保留參考，否則圖示會消失
    notifier = TrayNotifier(tray)           # 主執行緒物件：每場結束的通知
    worker.match_summary.connect(notifier.on_summary)
    if not A.api_key():
        tray.showMessage("索拉雷 Overlay", "找不到 API key（DA_API_KEY），將無法查詢隊友與對手資料",
                         QSystemTrayIcon.Warning, 10000)
    install_console_quit(app)
    # Qt 的 show() 只在這裡、偵測執行緒啟動前呼叫一次；之後主面板用 ShowWindowAsync 切換、
    # 畫布只重畫內容（Qt 的 show()/hide() 會同步等其他執行緒，和偵測執行緒死結過）
    from solare import capture
    h = capture.find_bdo_window()
    if h:
        x, y, w, hh = capture.client_rect_screen(h)
    else:
        g = app.primaryScreen().geometry()
        x, y, w, hh = g.x(), g.y(), g.width(), g.height()
    canvas.setGeometry(x, y, w, hh)
    canvas.show()                 # 透明、滑鼠點穿、沒資料時什麼都不畫
    overlay.show()
    overlay.set_shown(False)
    thread.start()

    code = app.exec()
    QMetaObject.invokeMethod(worker, "stop", Qt.BlockingQueuedConnection)
    thread.quit()
    thread.wait(3000)
    sys.exit(code)


if __name__ == "__main__":
    main()
