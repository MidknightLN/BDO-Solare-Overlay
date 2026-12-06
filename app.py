"""索拉雷進場判斷 Overlay（資料來源：Down Attack）

用法（專案根目錄）：
  .venv\\Scripts\\pythonw.exe app.py              # 開主視窗（設定都在主視窗裡）
  .venv\\Scripts\\python.exe  app.py 你的家門名稱     # 也可以從指令指定家門名稱（會存進 config.json）

運作：先開主視窗，在首頁按「開啟 overlay」才開始偵測。之後背景每秒看一次遊戲畫面（遊戲在前景才看）→
偵測到「等待入場」自動彈出 → 讀語音面板的隊友 → 查 Down Attack → 顯示提醒。開打後縮成一行。
關掉主視窗會縮到工作列右下圖示；結束程式在圖示的右鍵選單。
"""
import argparse
import ctypes
import html
import json
import os
import sys

from PySide6.QtCore import QMetaObject, QObject, QPoint, QThread, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QAction, QColor, QFont, QFontMetrics, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMenu, QPushButton, QSlider, QSystemTrayIcon, QVBoxLayout, QWidget)

from solare import advisor as A
from solare import icons
from solare import names
from solare.i18n import t as T
from solare import session as S

from solare import APP_DIR as ROOT   # 原始碼＝專案資料夾；exe＝exe 所在資料夾
CONFIG_PATH = os.path.join(ROOT, "config.json")
TICK_MS = 1000       # 平常每秒一次：只截比分條一小塊（約 1ms）
TICK_FAST_MS = 400   # 等待入場、還沒查到兩位隊友時：每 0.4 秒讀一次語音面板（約 100ms／次，只持續到查到為止）
HIDE_AFTER_START_MS = 5000   # 開打後幾毫秒把懸浮面板縮成一行
WDA_EXCLUDEFROMCAPTURE = 0x11
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
# overlay 預設不出現在截圖裡（才不會擋住偵測）。config.json 設 "show_in_screenshot": true 可暫時關閉，
# 方便截圖回報畫面問題（PrintScreen、剪取工具也會受這個設定影響）。
EXCLUDE_FROM_CAPTURE = True
OBS = None   # OBS 瀏覽器來源（config.json 的 obs.enabled 打開時才有）


def widget_png(widget):
    """把元件畫成 PNG（保留透明背景），給 OBS 網頁用。"""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    widget.grab().save(buf, "PNG")
    return bytes(data)


def game_rect():
    """遊戲畫面在螢幕上的位置 (x, y, w, h)（實體像素）；找不到遊戲回傳 None。"""
    try:
        from solare import capture
        h = capture.find_bdo_window()
        return capture.client_rect_screen(h) if h else None
    except Exception:
        return None


def apply_capture_exclusion(widget):
    if EXCLUDE_FROM_CAPTURE:
        ctypes.windll.user32.SetWindowDisplayAffinity(int(widget.winId()), WDA_EXCLUDEFROMCAPTURE)


def load_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_config(cfg, keys):
    """只寫回這次改的欄位：先讀檔案目前內容再更新，不會蓋掉程式執行中手動編輯 config.json 的其他欄位。"""
    disk = load_config()
    for k in keys:
        disk[k] = cfg[k]
    A.write_json(CONFIG_PATH, disk, indent=1)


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
    me_summary = Signal(dict)                # 自己的資訊（分數、近 20 場、今日戰績、連勝連敗）
    game_focus = Signal(bool)                # 遊戲是否在前景（畫布跟著顯示／隱藏）
    left = Signal()

    # 離場後重算相性：馬上試一次，API 還沒出現新場次就依序隔 1、2、5、10、20 分鐘再試（實測延遲可能很久）
    REFRESH_BACKOFF = (60, 120, 300, 600, 1200)
    REFRESH_TRIES = len(REFRESH_BACKOFF) + 1

    def __init__(self, my_nick, profile, my_rating=None):
        super().__init__()
        self.my_nick = my_nick
        self.profile = profile
        self.my_rating_val = my_rating or profile.get("rating")   # 自己的分數（遊戲面板讀到的優先）
        self.hwnd = None
        self.known = []   # 本場已查過的玩家 [(資料, 分數)]，開打後沿用
        self.mates = [None, None]   # 等待時確定的兩位隊友 [(資料, 分數)]（含手動改名），開打後我方欄優先對到他們
        self.aliases = {}  # 本場使用者手動改正的名字 {OCR 讀到的錯字: 改正後的名字}
        self.refresh_tries = 0
        self.next_refresh = 0.0
        self.game_focus_last = None
        self.icon_queue = S.load_icon_queue()   # 打完的場次截到的職業圖示，等 API 出現那場紀錄後學習（存在硬碟，重開不會丟）
        self.sides_state = None  # 開打後的雙方資料 [我方, 敵方, 畫面位置, 我方在哪邊]

    @Slot()
    def start(self):
        # Qt 建好後才載入（capture 會設 DPI，要在 QApplication 之後）
        from solare import capture, detector
        # 除錯：每次讀名字的截圖與 OCR 結果存到 cache/debug（診斷讀錯用，每場只有幾張小圖）
        self.cap = capture
        detector.prune_debug(os.path.join(A.CACHE_DIR, "debug"))
        self.tracker = detector.MatchTracker(self.my_nick, debug_dir=os.path.join(A.CACHE_DIR, "debug"))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(TICK_MS)
        self._fetch_my_rating_if_missing()
        self._emit_me()

    def _emit_me(self):
        """自己的資訊：用本機場次快取計算（不花 API）。"""
        from solare import history
        try:
            ms, _ = history.cached(self.my_nick)
            self.me_summary.emit(S.my_summary(self.my_nick, ms, self.my_rating_val))
        except Exception as e:
            self._log_event(f"自己的資訊計算失敗：{e}")

    def _fetch_my_rating_if_missing(self):
        """遊戲面板還沒讀過、個人檔案也沒有分數時，才查 API 一次（1 次請求）。"""
        if self.my_rating_val is not None:
            return
        try:
            d = A.fetch_player(self.my_nick, 1)
        except A.AdvisorError as e:
            self._log_event(f"自己的分數查詢失敗：{e}")
            return
        r = d and d.get("rank_rating")
        if r:
            self.my_rating_val = int(r)
            self.my_rating.emit(int(r))
            self._log_event(f"自己的分數由 API 取得：{r}")

    @Slot()
    def stop(self):
        """結束前在本執行緒停掉計時器（跨執行緒停止 Qt 計時器會出警告）；對戰中關閉時先存這場的血條紀錄。"""
        rec = self.tracker.take_unsaved() if getattr(self, "tracker", None) else None
        if rec:
            self._save_survival(rec)
        if getattr(self, "timer", None):
            self.timer.stop()
            self.timer.deleteLater()
            self.timer = None
        QThread.currentThread().quit()     # 計時器停好之後才結束執行緒（主視窗「關閉 overlay」用）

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
                self.my_rating_val = int(new["rating"])
                self.my_rating.emit(int(new["rating"]))
            self.status.emit(T("profile_refreshed"))
            self._learn_icons()
            self._emit_me()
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
        rec = self.tracker.take_unsaved()
        if rec:
            self._save_survival(rec)
        self.tracker.state, self.tracker.sides, self.tracker.misses = "idle", None, 0
        self.tracker.arena_server, self.tracker.server_off = None, 0
        self._queue_icons()
        self.known, self.sides_state = [], None
        stats = A.take_stats()
        S.log_decision({"type": "match_summary", **stats})
        self.match_summary.emit(stats)
        self.left.emit()
        self.refresh_tries, self.next_refresh = self.REFRESH_TRIES, 0.0

    def _save_survival(self, rec):
        """這場的血條紀錄存到 cache/survival_<伺服器>.jsonl（複盤算存活時間用）。"""
        from solare import survival
        try:
            survival.save(rec)
            res = survival.analyze(rec["samples"], rec.get("scale", 1.0))
            self._log_event(f"存活紀錄：{len(rec['samples'])} 筆、{len(res['rounds'])} 回合、存活秒數 {res['alive']}")
        except Exception as e:
            self._log_event(f"存活紀錄失敗：{e}")

    def _queue_icons(self):
        """離場時收這場截到的職業圖示。
        有開打：語音面板＋隊伍欄圖示排進待學清單，等 API 出現那場紀錄後標記。
        沒開打就離場（提前退出）：沒有場次紀錄可以對，語音面板圖示改用進場時查到的隊友資料直接學（S.voice_labels_from_cards）。"""
        import datetime
        tr = self.tracker
        vote = getattr(tr, "vote", None)
        if tr.last_sides is None:
            if vote is not None and vote.icons:
                labeled = S.voice_labels_from_cards([c for c, _ in self.known], vote.icons_for)
                try:
                    added = icons.learn("voice", labeled) if labeled else 0
                except Exception as e:
                    self._log_event(f"職業圖示學習失敗：{e}")
                    added = 0
                if added:
                    self._log_event(f"職業圖示學習（提前離場）：新增 {added} 筆")
                vote.icons.clear()
            return
        side = [(r[2], r[4]) for rows in tr.last_sides for r in rows if len(r) > 4 and r[4]]
        self.icon_queue.append({"time": datetime.datetime.now(), "voice": dict(vote.icons) if vote else {}, "side": side})
        tr.last_sides = None
        if vote is not None:
            vote.icons.clear()
        S.save_icon_queue(self.icon_queue)

    def _learn_icons(self):
        """相性更新成功＝API 已有新場次 → 用那場紀錄標記圖示、更新指紋；太舊（2 小時）對不到的丟掉。"""
        import datetime
        import time
        if not self.icon_queue:
            return
        try:
            names.known_names(self.my_nick, refresh=True)       # 新場次的玩家加進「遇過的人」
            n = S.learn_names(self.icon_queue, self.my_nick)
            if n:
                self._log_event(f"名字讀錯對照學習：新增 {n} 筆")
        except Exception as e:
            self._log_event(f"名字學習失敗：{e}")
        try:
            added, keep = S.learn_icons(self.icon_queue, self.my_nick)
        except Exception as e:
            self._log_event(f"職業圖示學習失敗：{e}")
            return
        limit = datetime.datetime.now() - datetime.timedelta(hours=2)
        self.icon_queue = [q for q in keep if q["time"] > limit]
        S.save_icon_queue(self.icon_queue)
        if added:
            self._log_event(f"職業圖示學習：新增 {added} 筆")
        if self.icon_queue and not self.refresh_tries:
            # 剛打完的那場 API 還沒出現（紀錄常晚幾分鐘）：照 REFRESH_BACKOFF 再更新幾次，對到就學
            self.refresh_tries, self.next_refresh = self.REFRESH_TRIES, time.time() + self.REFRESH_BACKOFF[0]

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
            _, _, gw, gh = cap.client_rect_screen(self.hwnd)
            self.tracker.set_screen(gw, gh)     # 換解析度時偵測區域跟著調整
        except Exception:
            pass

        try:
            events = self.tracker.tick(grab)
        except Exception as e:  # 視窗剛關閉、截圖失敗等：下次再試
            self.status.emit(T("detect_error", e=e))
            self.hwnd = None
            return
        for text in self.tracker.scale_events:     # 縮放比例變動：診斷區域截歪用
            self._log_event(text)
        self.tracker.scale_events.clear()
        self._adjust_tick()
        for ev in events:
            kind = ev[0]
            if kind != "my_rating":
                self._log_event(kind)
            if kind == "waiting":
                self.known, self.aliases, self.sides_state = [], {}, None
                self.mates = [None, None]
                self.waiting.emit()
                self.status.emit(T("reading_names"))
            elif kind == "teammates":
                self._resolve(ev[1])
            elif kind == "panel_missing":
                self.status.emit(T("panel_missing"))
            elif kind == "started":
                self.started.emit()
            elif kind == "sides":
                self._resolve_sides(ev[1], ev[2], ev[3], ev[4])
            elif kind == "survival":
                self._save_survival(ev[1])
            elif kind == "left":
                self._queue_icons()
                self.known, self.sides_state = [], None
                stats = A.take_stats()          # 本場 API 查詢次數（上一場結束到現在）
                S.log_decision({"type": "match_summary", **stats})
                self.match_summary.emit(stats)
                self.left.emit()
                self.refresh_tries, self.next_refresh = self.REFRESH_TRIES, 0.0   # 下一次 tick 就重算相性
            elif kind == "my_rating":
                self.my_rating_val = ev[1]
                self.my_rating.emit(ev[1])
                self._emit_me()

    def _my_card(self):
        """自己的血條旁資訊：用本機場次快取（近 20 場），不查 API（使用者要求不查自己）。"""
        from solare import history
        ms, _ = history.cached(self.my_nick)
        card, _ = S.card_from_player({"user_nickname": self.my_nick, "matches": ms[:A.RULES["recent_n"]]})
        card["me"] = True
        return card

    def _resolve_sides(self, mine_rows, enemy_rows, mine_side, me_y=None):
        A.set_deadline(40)

        def with_known(rows):
            """每一列的寫法前面加上「最可能是哪個遇過的人」。"""
            return [(r[0], r[1], names.expand([r[2] or [r[0]]], self.my_nick)[0], *r[3:]) for r in rows]
        mine_rows, enemy_rows = with_known(mine_rows), with_known(enemy_rows)
        # 我方欄除了自己就是等待時確定的兩位隊友：名字相近就直接用（OCR 讀錯字不會另外查成別人）
        sure = [m for m in self.mates if m and m[0].get("verified")]
        paired = S.match_mates(mine_rows, sure)
        mine_fixed = [(S.with_icon_class(sure[j][0], r[3] if len(r) > 3 else None), sure[j][1], r[1])
                      for i, r in enumerate(mine_rows) if (j := paired.get(i)) is not None]
        mine_rows = [r for i, r in enumerate(mine_rows) if i not in paired]

        def side(rows):
            try:
                return S.resolve_side(rows, self.known, self.status.emit)
            except A.AdvisorError as e:
                self.status.emit(T("query_failed_status", e=e))
                # 查詢失敗也至少顯示名字，標上查詢失敗（不要整張卡消失）
                return [({**S.card_from_matches(r[0], []), "verified": False, "failed": True}, None, r[1])
                        for r in rows]
        try:
            mine, enemy = side(mine_rows) if mine_rows else [], side(enemy_rows)
        finally:
            A.set_deadline(None)
        mine = sorted(mine_fixed + mine, key=lambda x: x[2])
        enemy = self._fill_unread(enemy)
        if me_y is not None:
            try:
                mine.append((self._my_card(), self.my_rating_val, me_y))
            except Exception as e:      # 快取讀不到也不影響隊友、對手的顯示
                self._log_event(f"自己的資訊讀取失敗：{e}")
        try:
            geom = tuple(self.cap.client_rect_screen(self.hwnd)) + (self.tracker.layout.s,)
        except Exception:
            return
        self.sides_state = [mine, enemy, geom, mine_side]   # 修改對手名字時重算、重畫
        self._emit_sides()

    def _fill_unread(self, enemy):
        """隊伍欄有列讀不到名字：補一格空白的對手（名字空白、標「讀不到」），懸浮面板照樣能打字查詢。"""
        lay = self.tracker.layout
        tol = lay.slot_tolerance
        for y in lay.slots:
            if not any(abs(e[2] - y) < tol for e in enemy):
                enemy.append(({**S.card_from_matches("", []), "verified": False, "unread": True}, None, y))
        return sorted(enemy, key=lambda x: x[2])

    def _emit_sides(self):
        """對手提示依最新的雙方資料重算（先拿掉舊的提示），再送給畫布與懸浮面板。"""
        mine, enemy, geom, mine_side = self.sides_state
        strip = lambda rows: [({k: v for k, v in c.items() if k != "hint"}, r, y) for c, r, y in rows]
        mine, enemy = S.opponent_hints(strip(mine), strip(enemy), self.my_rating_val)
        self.sides_ready.emit(mine, enemy, geom, mine_side)

    @Slot(int, str)
    def refetch_enemy(self, idx, nick):
        """使用者修改對手名字（開打後）：重查這個人，職業仍以隊伍欄圖示為準，更新血條旁資訊。"""
        if not self.sides_state or not (0 <= idx < len(self.sides_state[1])):
            return
        self._log_event(f"手動查詢 對手第{idx + 1}位 → {nick}")
        old, _, y = self.sides_state[1][idx]
        A.set_deadline(20)
        try:
            card, rating = S.lookup(nick, self.known, self.status.emit, exact=True)
        except A.AdvisorError as e:
            self.status.emit(T("query_nick_failed", nick=nick, e=e))
            return
        finally:
            A.set_deadline(None)
        if card.get("verified"):
            names.remember_alias(old["nick"], card["nick"])
        if old.get("class_manual"):
            card = S.with_manual_class(card, (old["class"], old["branch"]) if old["class"] is not None else None)
        elif old.get("class_src") == "icon":
            card = S.with_icon_class(card, old["class"])
        self.sides_state[1][idx] = (card, rating, y)
        self._emit_sides()

    @Slot(int, object)
    def set_enemy_class(self, idx, choice):
        """使用者手動選對手職業（開打後）：不查 API，用他已查到的近期紀錄重算該職業的比例與勝率。"""
        if not self.sides_state or not (0 <= idx < len(self.sides_state[1])):
            return
        card, rating, y = self.sides_state[1][idx]
        self._log_event(f"手動選職業 對手第{idx + 1}位 → {A.class_label(*choice) if choice else '?'}")
        self.sides_state[1][idx] = (S.with_manual_class(card, choice), rating, y)
        self._emit_sides()

    def _resolve(self, candidates):
        """名字一出現就呼叫（隊友陸續進頻道會呼叫多次；查過的沿用 self.known）。
        candidates = [[寫法…], …]（每組一人，最可能的寫法在前）。每人通常只要 1 次 /players 請求，
        查不到才試第二種寫法（最多 2 次）；兩位都查到就不再查。自己的分數不查 API。"""
        mates, ratings, err = [], [], ""
        candidates = S.apply_aliases(candidates, self.aliases)   # 手動改正過的名字不會被 OCR 錯字蓋回去
        candidates = names.expand(candidates, self.my_nick)        # 像遇過的人（OCR 漏字、錯字）→ 先查那個人
        A.set_deadline(30)
        try:
            mates, ratings = S.resolve_teammates(candidates, self.known, progress=self.status.emit)
            # 職業以語音面板的圖示為準（認得出來時）；分支依近期比例
            mates = [S.with_icon_class(m, icons.vote(self.tracker.vote.icons_for(m["nick"]), "voice"))
                     if m.get("nick") not in (None, "?") else m for m in mates]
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
        self.mates = [(m, r) for m, r in zip(mates, ratings)][:2] + [None] * (2 - min(2, len(mates)))
        self.mates_ready.emit(mates, ratings, err)

    @Slot(int, str, str)
    def refetch(self, idx, old, nick):
        """使用者手動改名：記下「錯字 → 改正」，之後 OCR 再讀到錯字一律換成改正的名字。"""
        if old and old != "?":
            self.aliases[old] = nick
        self._log_event(f"手動查詢 第{idx + 1}位：{old} → {nick}")
        A.set_deadline(20)
        try:
            t, r = S.lookup(nick, self.known, self.status.emit, exact=True)   # 查過同名的就沿用，不重複查
            if t.get("verified"):
                names.remember_alias(old, t["nick"])            # 永久記住：下次 OCR 讀成 old 就直接查改正的名字
            if 0 <= idx < 2:
                self.mates[idx] = (t, r)
            self.mate_updated.emit(idx, t, r)
            verified = {m["nick"] for m, _ in self.known if m.get("verified")}
            if len(verified) >= 2:
                self.tracker.teammates_done()
        except A.AdvisorError as e:
            self.status.emit(T("query_nick_failed", nick=nick, e=e))
        finally:
            A.set_deadline(None)


# ---------------------------------------------------------------- 畫面
# 職業選單分兩個：先選職業、再選覺醒／繼承（單一型態職業的第二個選單停用）
def class_items():
    """職業選單（依顯示語言）；啟動套用設定後才建立。"""
    from solare import i18n
    return [(T("class_unknown_item"), None)] + [(i18n.class_name(c), c) for c in sorted(A.CLASS_NAMES)]


def branch_items():
    return [(T("awakening"), A.AWAKENING), (T("succession"), A.SUCCESSION)]


def class_combos():
    """職業下拉（第一層）＋覺醒／繼承下拉（第二層，選了職業才能選）。"""
    cls = QComboBox()
    for label, code in class_items():
        cls.addItem(label, code)
    cls.setMaxVisibleItems(16)
    cls.setSizeAdjustPolicy(QComboBox.AdjustToContents)   # 寬度跟著最長的職業名稱，不會被截斷
    br = QComboBox()
    for label, code in branch_items():
        br.addItem(label, code)
    br.setEnabled(False)
    br.setSizeAdjustPolicy(QComboBox.AdjustToContents)
    br.setMinimumWidth(78)                  # 「覺醒」「繼承」兩個字加下拉箭頭
    return cls, br


def combo_choice(cls, br):
    """兩層下拉目前選的職業 → (職業, 分支)；職業選「未知」回傳 None。單一型態職業分支固定，其他沒選分支時預設覺醒。"""
    c = cls.currentData()
    if c is None:
        return None
    if c in A.SINGLE_FORM:
        return c, A.SINGLE_FORM[c]
    if br.currentIndex() < 0:
        set_combo(br, A.AWAKENING)
    return c, br.currentData()


def show_class(cls, br, c, b):
    """把 (職業, 分支) 顯示到兩層下拉（不觸發訊號）；職業未知或單一型態時分支空白、不能選。"""
    set_combo(cls, c)
    has_branch = c is not None and c not in A.SINGLE_FORM
    br.setEnabled(has_branch)
    if has_branch:
        set_combo(br, b)
    else:
        br.blockSignals(True)
        br.setCurrentIndex(-1)
        br.blockSignals(False)


def set_info(label, text):
    """隊友／對手那一行的資訊：最小寬度設成整行文字的寬度，懸浮面板會跟著變寬，不會被右邊的按鈕蓋住。
    （有自動換行的原因文字時，Qt 算出的懸浮面板寬度會比這一行需要的窄）"""
    label.setText(text)
    label.setMinimumWidth(label.sizeHint().width())


def set_combo(combo, value):
    """依 userData 選到對應項目，不觸發 changed 訊號。"""
    combo.blockSignals(True)
    combo.setCurrentIndex(max(0, combo.findData(value)))
    combo.blockSignals(False)

STYLE = """
QWidget#panel { background: rgb(18, 20, 26); border: 1px solid #3a3f4b; }
QLabel { color: #e6e6e6; font-size: 13px; }
QLabel#verdict { font-size: 22px; font-weight: bold; padding: 2px 0; }
QLabel#me { color: #9ad0ff; font-size: 12px; }
QLabel#reason { color: #c8c8c8; }
QLabel#footer { color: #8a8f99; font-size: 11px; }
QLineEdit, QComboBox { background: #262a33; color: #e6e6e6; border: 1px solid #3a3f4b;
                       border-radius: 3px; padding: 1px 4px; font-size: 13px; }
QPushButton { background: #262a33; color: #e6e6e6; border: 1px solid #3a3f4b;
              border-radius: 3px; padding: 1px 6px; font-size: 12px; }
QSlider::groove:horizontal { height: 4px; background: #3a3f4b; border-radius: 2px; }
QSlider::handle:horizontal { width: 10px; margin: -4px 0; background: #9aa0a6; border-radius: 5px; }
"""
VERDICT_STYLE = {          # "退出" 是內部值（＝有提醒），畫面只顯示提醒文字
    "打": ("ok", "#4cc26b"),
    "退出": (None, "#f0a020"),
    None: ("nodata", "#9aa0a6"),
}


class Overlay(QWidget):
    refetch = Signal(int, str, str)   # 位置、原本的名字（OCR 讀到的）、改正後的名字
    refetch_enemy = Signal(int, str)   # 開打後修改對手名字：第幾位、改正後的名字
    enemy_class = Signal(int, object)  # 開打後手動選對手職業：第幾位、(職業, 分支) 或 None
    opacity_changed = Signal(int)      # 透明度拉條（30～100%）

    def __init__(self, cfg, profile):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.cfg, self.profile = cfg, profile
        self.mates, self.ratings, self.err = [], [], ""
        self.manual_class = {}     # 本場手動選的職業 {名字: (職業, 分支) 或 None}
        self.entry = None          # 本場判斷紀錄（開打或離場時寫入）
        self.deciding = False      # 只有「等待入場」期間才登記判斷（賽後重算相性／讀到分數不可產生紀錄）
        # 不用半透明背景：半透明（layered）視窗可能讓中文輸入法無法輸入，懸浮面板要能打字
        self.setAttribute(Qt.WA_StyledBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)  # 彈出時不搶遊戲焦點
        self.setStyleSheet(STYLE)

        panel = QWidget(self)
        panel.setObjectName("panel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(panel)
        panel_lay = QVBoxLayout(panel)
        panel_lay.setContentsMargins(12, 8, 12, 8)

        # 縮小模式：只剩一行（開打後自動縮小，點「展開」恢復）
        self.mini = QWidget()
        mini_lay = QHBoxLayout(self.mini)
        mini_lay.setContentsMargins(0, 0, 0, 0)
        self.mini_text = QLabel(objectName="me")
        expand = QPushButton(T("expand"))
        expand.setCursor(Qt.PointingHandCursor)
        expand.clicked.connect(lambda: self.set_compact(False))
        mini_lay.addWidget(self.mini_text, 1)
        mini_lay.addWidget(expand)
        panel_lay.addWidget(self.mini)
        self.mini.setVisible(False)
        self.compact = False

        # 完整模式
        self.full = QWidget()
        panel_lay.addWidget(self.full)
        lay = QVBoxLayout(self.full)
        lay.setContentsMargins(0, 0, 0, 0)

        top = QHBoxLayout()
        self.me_line = QLabel(objectName="me")     # 自己的資訊（分數、近 20 場、今日戰績、連勝連敗）
        collapse = QPushButton(T("collapse"))
        collapse.setCursor(Qt.PointingHandCursor)
        collapse.clicked.connect(lambda: self.set_compact(True))
        # 透明度拉條：拉了就生效並存檔（懸浮面板與血條旁資訊一起變）
        self.opacity = QSlider(Qt.Horizontal, minimum=30, maximum=100, singleStep=5, pageStep=10)
        self.opacity.setFixedWidth(70)
        self.opacity.setValue(max(30, min(100, int(cfg.get("opacity", 100)))))
        self.opacity.setToolTip(T("opacity_tip", v=self.opacity.value()))
        self.opacity.valueChanged.connect(self._opacity_edited)
        top.addWidget(self.me_line, 1)
        top.addWidget(self.opacity)
        top.addWidget(collapse)
        lay.addLayout(top)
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
            name.setMinimumWidth(170)                # 長名字（例：8～9 個中文字）也要看得到
            name.setPlaceholderText(T("name_placeholder"))
            # 只有按 Enter 才查詢（離開輸入框不送出，避免遊戲移動鍵 WASD 誤打進來被當成名字查）
            name.returnPressed.connect(lambda i=i: self._name_edited(i))
            cls, br = class_combos()
            cls.currentIndexChanged.connect(lambda _, i=i: self._class_edited(i))
            br.currentIndexChanged.connect(lambda _, i=i: self._class_edited(i))
            info = QLabel()
            grab = QLabel()
            grid.addWidget(name, i, 0)
            grid.addWidget(cls, i, 1)
            grid.addWidget(br, i, 2)
            grid.addWidget(grab, i, 3)
            grid.addWidget(info, i, 4)
            black = QPushButton(T("mark"))             # 黑名單：標記過的人再當隊友就提醒
            black.setMinimumWidth(72)
            black.setCursor(Qt.PointingHandCursor)
            black.clicked.connect(lambda _=False, i=i: self._toggle_black(i))
            grid.addWidget(black, i, 5)
            self.black_btns.append(black)
            self.rows.append((name, cls, br, grab, info))
        lay.addLayout(grid)

        # 開打後：對手（名字讀錯可以改、職業認錯可以選）
        self.enemy_header = QLabel(T("enemies_header"), objectName="reason")
        self.enemy_header.setVisible(False)
        lay.addWidget(self.enemy_header)
        egrid = QGridLayout()
        self.enemy_rows = []
        for i in range(3):
            name = QLineEdit()
            name.setMinimumWidth(170)
            name.returnPressed.connect(lambda i=i: self._enemy_edited(i))
            cls, br = class_combos()
            cls.currentIndexChanged.connect(lambda _, i=i: self._enemy_class_edited(i))
            br.currentIndexChanged.connect(lambda _, i=i: self._enemy_class_edited(i))
            info = QLabel()
            egrid.addWidget(name, i, 0)
            egrid.addWidget(cls, i, 1)
            egrid.addWidget(br, i, 2)
            egrid.addWidget(info, i, 3)
            for w in (name, cls, br, info):
                w.setVisible(False)
            self.enemy_rows.append((name, cls, br, info))
        egrid.setColumnStretch(3, 1)
        lay.addLayout(egrid)
        self.enemies = []

        foot = QHBoxLayout()
        self.status = QLabel(objectName="footer")
        foot.addWidget(self.status, 1)
        foot.addWidget(QLabel(T("source"), objectName="footer"))
        lay.addLayout(foot)

        self.hide_timer = QTimer(self, singleShot=True, timeout=lambda: self.set_compact(True))
        self.obs_timer = QTimer(self, singleShot=True, interval=200, timeout=self._push_obs)
        self._obs_rect = None            # 上次推給 OBS 時的遊戲畫面位置
        # 遊戲晚開、移動、改解析度時重新推送（面板本身沒變化也要讓直播畫面對齊）
        self.obs_watch = QTimer(self, interval=2000, timeout=self._watch_obs)
        self.obs_watch.start()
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

    def _fit(self):
        """依內容縮放：寬度至少要放得下每一列（面板的最小寬度），高度依換行後的內容。
        內層版面的尺寸要等 Qt 處理完版面更新才準，所以先縮放一次，事件處理完再縮放一次。"""
        self._fit_now()
        QTimer.singleShot(0, self._fit_now)

    def _fit_now(self):
        self.layout().activate()
        hint = self.sizeHint()
        panel = self.layout().itemAt(0).widget()
        # 視窗有自訂最小寬度，Qt 不會自動套用版面的最小寬度，所以自己取較大的
        w = max(hint.width(), panel.minimumSizeHint().width(), self.minimumWidth())
        h = self.heightForWidth(w)
        self.resize(w, max(h if h > 0 else hint.height(), self.minimumHeight()))

    def _opacity_edited(self, v):
        self.opacity.setToolTip(T("opacity_tip", v=v))
        self.cfg["opacity"] = v
        save_config(self.cfg, ["opacity"])
        self.opacity_changed.emit(v)

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self.cfg["pos"] = [self.x(), self.y()]
            save_config(self.cfg, ["pos"])
            self.schedule_obs()

    # --- 事件
    @Slot()
    def on_waiting(self):
        self.hide_timer.stop()
        self._clear_enemies()
        self.set_compact(False)          # 進場等待：完整懸浮面板
        self._finish_entry("退")  # 上一場若沒開打就離場，視為退出（保險；正常在 on_left 已寫）
        self.deciding = True
        self.mates, self.ratings, self.err = [], [], ""
        self.manual_class = {}
        self.verdict.setText(T("entering"))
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
    @Slot(dict)
    def on_me(self, d):
        self.me_line.setText(me_text(d, self.cfg.get("my_rating")))
        self.schedule_obs()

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
        save_config(self.cfg, ["my_rating"])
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
        self.status.setText(err or T("done"))
        self.recompute()

    @Slot(int, dict, object)
    def on_mate_updated(self, idx, t, rating):
        self._ensure_mates()
        self.mates[idx], self.ratings[idx] = t, rating
        self.status.setText(T("updated", nick=t["nick"]) if t.get("verified") else T("not_found_nick", nick=t["nick"]))
        self.recompute()

    @Slot()
    def on_started(self):
        self._finish_entry("打")
        self.hide_timer.start(HIDE_AFTER_START_MS)

    @Slot()
    def on_left(self):
        self._finish_entry("退")
        self._clear_enemies()
        self.set_compact(False)          # 下次顯示時是完整懸浮面板
        self.set_shown(False)

    def schedule_obs(self):
        if OBS is not None:
            self.obs_timer.start()

    def _watch_obs(self):
        if OBS is not None and game_rect() not in (None, self._obs_rect):
            self.schedule_obs()

    def _push_obs(self):
        """懸浮面板畫成圖交給 OBS 網頁，位置換算成相對遊戲畫面的比例。"""
        rect = game_rect()
        if OBS is None or rect is None or not rect[2] or not rect[3]:     # 遊戲縮到最小時大小是 0
            return
        self._obs_rect = rect
        gx, gy, gw, gh = rect
        dpr = self.devicePixelRatioF()
        OBS.update("panel", widget_png(self), visible=self.shown,
                   x=(self.x() * dpr - gx) / gw, y=(self.y() * dpr - gy) / gh, w=self.width() * dpr / gw)

    def set_shown(self, visible):
        """顯示／隱藏懸浮面板。用 Windows 的 ShowWindowAsync（只排進佇列、立即返回），
        不用 Qt 的 show()/hide()：後者會同步等其他執行緒回應，和偵測執行緒死結過。
        Qt 的 show() 只在程式啟動、偵測執行緒還沒開始前呼叫一次（見 main）。"""
        self.shown = visible
        ctypes.windll.user32.ShowWindowAsync(int(self.winId()), SW_SHOWNOACTIVATE if visible else SW_HIDE)
        self.schedule_obs()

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

    @Slot(list, list, tuple, str)
    def on_sides(self, mine, enemy, geom, mine_side):
        """開打後雙方資料（偵測執行緒送來）：對手列在懸浮面板，名字讀錯可以改。
        懸浮面板開打後縮成一行（不擋畫面），點「展開」就能改名。"""
        self.enemies = enemy
        self.enemy_header.setVisible(True)
        self._update_mini()
        for k, (name, cls, br, info) in enumerate(self.enemy_rows):
            if k >= len(enemy):
                for w in (name, cls, br, info):
                    w.setVisible(False)
                continue
            card, r, _ = enemy[k]
            if not name.hasFocus():
                name.setText(card["nick"])
            name.setPlaceholderText(T("unread_type") if card.get("unread") else "")
            show_class(cls, br, card["class"], card["branch"])
            set_info(info, "  ".join(t for t, _, _ in card_segments(card, r) if t.strip() != card["nick"]))
            for w in (name, cls, br, info):
                w.setVisible(True)
        self.layout().activate()
        self._fit()
        self.schedule_obs()

    def set_compact(self, compact):
        """縮成一行／展開成完整懸浮面板（只切換內部元件，不動視窗本身的顯示，避免和偵測執行緒死結）。"""
        if compact and not self.compact:
            self._full_width = self.width()           # 縮小後維持原本的寬度，只變矮（位置、大小不會差太多，好找）
        self.compact = compact
        self.setMinimumWidth(max(460, getattr(self, "_full_width", 460)) if compact else 460)
        self.full.setVisible(not compact)
        self.mini.setVisible(compact)
        self._update_mini()
        self.layout().activate()
        self._fit()
        self.schedule_obs()

    def _update_mini(self):
        """縮小時那一行：開打後顯示對手人數與查不到的人；等待時顯示提醒。"""
        if self.enemies:
            bad = sum(1 for c, _, _ in self.enemies if not c.get("verified"))
            text = T("mini_enemies", n=len(self.enemies))
            if bad:
                text += "　" + T("mini_unverified", n=bad)
        else:
            text = self.verdict.text().replace("\n", "　")
        self.mini_text.setText(text)

    def _clear_enemies(self):
        self.enemies = []
        self.enemy_header.setVisible(False)
        for name, cls, br, info in self.enemy_rows:
            name.clear()
            info.clear()
            show_class(cls, br, None, None)
            for w in (name, cls, br, info):
                w.setVisible(False)
        self.layout().activate()
        self._fit()

    def _enemy_edited(self, i):
        nick = self.enemy_rows[i][0].text().strip()
        if nick and i < len(self.enemies) and nick != self.enemies[i][0]["nick"]:
            self.status.setText(T("requery", nick=nick))
            self.refetch_enemy.emit(i, nick)
        self.return_focus_to_game()

    def _enemy_class_edited(self, i):
        """手動選對手職業：交給偵測執行緒更新這位對手的資料，血條旁資訊跟著重畫。"""
        if i < len(self.enemies):
            _, cls, br, _ = self.enemy_rows[i]
            self.enemy_class.emit(i, combo_choice(cls, br))

    def _name_edited(self, i):
        nick = self.rows[i][0].text().strip()
        self._ensure_mates()
        if nick and nick != self.mates[i]["nick"]:
            self.status.setText(T("requery", nick=nick))
            self.refetch.emit(i, self.mates[i]["nick"], nick)
        self.return_focus_to_game()

    def return_focus_to_game(self):
        """按下 Enter 後把鍵盤焦點還給遊戲，之後的移動鍵不會再打進輸入框。"""
        for w in [r[0] for r in self.rows] + [r[0] for r in self.enemy_rows]:
            w.clearFocus()
        try:
            from solare import capture
            h = capture.find_bdo_window()
            if h:
                ctypes.windll.user32.SetForegroundWindow(h)
        except Exception:
            pass

    def _toggle_black(self, i):
        """標記／取消標記：加入或移出黑名單，立即重算。"""
        self._ensure_mates()
        nick = self.mates[i]["nick"]
        if not nick or nick == "?":
            self.status.setText(T("no_name_to_mark"))
            return
        added = S.toggle_blacklist(self.blacklist, nick, load_config().get("blacklist", []))
        self.status.setText(T("marked_msg" if added else "unmarked", nick=nick))
        save_config(self.cfg, ["blacklist"])
        self.recompute()

    def _class_edited(self, i):
        self._ensure_mates()
        _, cls, br, _, _ = self.rows[i]
        choice = combo_choice(cls, br)
        self.mates[i]["class"], self.mates[i]["branch"] = choice if choice else (None, None)
        self.mates[i]["class_manual"] = True
        self.manual_class[self.mates[i]["nick"]] = choice   # 第二位隊友出現、名單重整時保留
        self.recompute()

    # --- 重算並畫出來（decide 是純計算，不打 API）
    def recompute(self):
        if not self.mates:
            return
        if all(not m.get("verified") and m["class"] is None for m in self.mates):
            verdict, log = None, [T("both_unknown")]
        else:
            # 自己的分數：遊戲內索拉雷面板讀到的值優先，沒有才用個人檔案存的（不另外查 API）
            verdict, log = S.evaluate(self.profile, self.cfg.get("my_rating"), self.mates, self.ratings,
                                      self.blacklist)
        text, color = VERDICT_STYLE[verdict]
        if text is not None:
            text = T(text)
        else:
            text = "\n".join("⚠ " + h for h in S.headlines(verdict, log))
        if verdict is not None and any(m["nick"] == "?" for m in self.mates):
            text = T("provisional") + text            # 先依已出現的隊友判斷，第二位出現後會更新
            log = log + [T("wait_second")]
        self.verdict.setText(text)
        self.verdict.setStyleSheet(f"color: {color};")
        lines = [html.escape(x) for x in log]
        if self.err:                          # 查詢失敗要看得到，不然只會看到「查無此人」
            lines.insert(0, f"<span style='color:#e5534b'><b>{html.escape(T('query_failed', e=self.err))}</b></span>")
        self.reasons.setText("<br>".join(lines))

        for (name, cls, br, grab, info), m, r in zip(self.rows, self.mates, self.ratings):
            if not name.hasFocus():            # 使用者正在輸入時不要覆蓋
                name.setText(m["nick"])
            show_class(cls, br, m["class"], m["branch"])
            badge, color = grab_badge(m)
            grab.setText(badge)
            grab.setStyleSheet(f"color: {color}; font-weight: bold;")
            parts = [T("rating_pts", r=r) if r is not None else T("rating_unknown")]
            if m.get("share") is not None and not m.get("class_manual"):
                parts.append(T("usage", p=f"{m['share']:.0%}"))
            if m.get("class_wr") is not None and not m.get("class_manual"):
                parts.append(T("class_wr", p=f"{m['class_wr']:.0%}", n=m["class_n"]))
            if m["recent_wr"] is not None:
                parts.append(T("recent_wr", n=m["recent_n"], p=f"{m['recent_wr']:.0%}"))
            cv = S.compat_value(self.profile, m["class"], m["branch"])   # 這場隊友職業跟你的相性
            if cv is not None:
                parts.append(T("compat", v=f"{cv:+.0%}"))
            elif m["class"] is not None:
                parts.append(T("compat_none"))
            if not m.get("verified"):
                parts.append(T("not_found_edit"))
            set_info(info, "  ".join(parts))
        for k, btn in enumerate(self.black_btns):   # 黑名單按鈕：已標記的顯示紅色「取消標記」
            black = k < len(self.mates) and S.is_blacklisted(self.mates[k]["nick"], self.blacklist)
            btn.setText(T("unmark") if black else T("mark"))
            btn.setStyleSheet("color:#ffffff; background:#b8322c;" if black else "")
        if self.compact:
            self._update_mini()
        # 原因行數會變，先讓版面重算再縮放，否則文字會疊在一起
        for w in (self.reasons, *[r[4] for r in self.rows]):
            w.updateGeometry()
        self.layout().activate()
        self._fit()
        self.schedule_obs()

        if not self.deciding:     # 賽後才重算（相性更新、讀到新分數）：只更新畫面，不登記判斷
            return
        self.entry = {"mates": [{**{k: m.get(k) for k in ("nick", "class", "branch", "recent_wr",
                                                          "recent_n", "verified", "class_manual")},
                                 "class_recent": A.class_recent_count(m)}      # 練角門檻改了也能用自己的紀錄重算
                                for m in self.mates],
                      "ratings": self.ratings,
                      "my_rating": self.cfg.get("my_rating", self.profile.get("rating")),
                      "verdict": verdict, "reasons": log}


def grab_badge(card):
    """抓技標示：GRAB 表是整數時顯示招數，只有 True/False 時顯示有無。"""
    if card["class"] is None:
        return T("class_q"), "#9aa0a6"
    if not A.grab_known(card["class"], card["branch"]):
        return T("grab_q"), "#9aa0a6"            # 職業知道但分支未知，兩個分支抓技不同
    n = A.grab_count(card["class"], card["branch"])
    if not n:
        return T("grab_none"), "#e5534b"
    return T("grab_n", n=n), "#4cc26b"


WHITE, GREY, RED = "#f2f2f2", "#b8bcc4", "#ff6b63"


def card_segments(card, rating, black=False):
    """血條旁一行的文字片段 [(文字, 顏色, 粗體)]：分數、職業(常用比例)、抓技數、該職業近期勝率。
    black：黑名單裡的人，最前面標紅色「雷」。"""
    cls = A.class_label(card["class"], card["branch"]) if card["class"] is not None else T("class_q")
    badge, color = grab_badge(card)
    seg = [(T("marked") + " ", RED, True)] if black else []
    if card.get("me"):
        seg.append((T("me") + " ", "#4cc26b", True))
    if not card.get("verified"):   # 名字遊戲隊伍欄就有；只有查不到時才顯示，方便看出是哪個名字出問題
        seg.append((card["nick"] + " ", GREY, False))
    seg.append((f"{rating}" if rating is not None else T("rating_unknown"), WHITE, True))
    seg.append(("  " + cls, WHITE, False))
    if card.get("share") is not None and card["share"] < 1:
        seg.append((f"{card['share']:.0%}", GREY, False))
    if card["class"] is not None:          # 職業未知時抓技也未知，不重複顯示「職業?」
        seg.append(("  " + badge, color, True))
    if card.get("class_wr") is not None:
        seg.append(("  " + T("class_wr_short", p=f"{card['class_wr']:.0%}", n=card["class_n"]), WHITE, False))
    elif card.get("unread"):
        seg.append(("  " + T("unread"), RED, False))
    elif card.get("failed"):
        seg.append(("  " + T("failed"), RED, False))
    elif not card.get("verified"):
        seg.append(("  " + T("not_found"), GREY, False))
    if card.get("hint"):                   # 對手提示（比你高／低很多）、我方「注意保護」
        text, color = card["hint"]
        seg.append(("  " + text, color, True))
    return seg


def me_text(d, rating=None):
    """懸浮面板最上面一行：我 名字 職業 分數｜近 20 場｜今日｜連勝連敗。"""
    parts = [T("me") + " " + d["nick"]]
    if d.get("class"):
        parts[0] += " " + A.class_label(*d["class"])
    r = rating or d.get("rating")
    if r:
        parts[0] += " " + T("me_rating", r=r)
    if d["recent_n"]:
        w, n = d["recent_w"], d["recent_n"]
        parts.append(T("me_recent", n=n, p=f"{w / n:.0%}", w=w, l=n - w))
    parts.append(T("me_today", n=d["today_n"], w=d["today_w"], pts=f"{d['today_pts']:+d}") if d["today_n"]
                 else T("me_today_none"))
    if abs(d["streak"]) >= 2:
        parts.append(T("me_win_streak" if d["streak"] > 0 else "me_lose_streak", n=abs(d["streak"])))
    return T("sep").join(parts)


class GameCanvas(QWidget):
    """像 Epic Pen 一樣的透明畫布：一個視窗剛好蓋住遊戲畫面，滑鼠點穿、拖不動、不出現在截圖裡。
    開打後把雙方資訊直接畫在各自血條旁：半透明深色底條緊貼血條外緣，高度對齊那一列。"""
    # 遊戲隊伍欄三列血條的固定高度（2560x1369 樣本量測）；OCR 位置貼齊到最近的一列
    SLOTS = (0.4497, 0.5060, 0.5624)
    EDGE_LEFT, EDGE_RIGHT = 0.123, 0.878   # 左欄右緣／右欄左緣（比例，樣本量測）
    FONT = 0.0105                          # 字高（相對遊戲畫面高）；2560x1369 約 14px
    STRIP_H = 0.030                        # 底條高度（相對遊戲畫面高）
    STRIP_ALPHA = 150                      # 底條透明度（0 透明～255 不透明）

    def snap(self, yc):
        best = min(self.SLOTS, key=lambda s: abs(s - yc))
        return best if abs(best - yc) < 0.025 else yc

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.rows = []      # [(side, y比例, 片段)]
        self.focused = True
        self.blacklist = []  # main() 會換成和懸浮面板共用的黑名單（config.json）

    def showEvent(self, e):
        super().showEvent(e)
        apply_capture_exclusion(self)

    def show_teams(self, left_cards, right_cards, geom):
        """geom = 遊戲畫面 (x, y, w, h[, 介面縮放比例]) 實體像素；cards = [(資料, 分數, y比例)]。
        位置、字級依畫面大小與介面縮放比例（solare.layout）。
        注意：畫布在程式啟動時顯示一次後就不再 show()/hide()（會和偵測執行緒死結，實際發生過），
        要出現或消失都只改內容再 update()（非同步重畫）。"""
        from solare import layout as L
        gx, gy, cw, ch = geom[:4]
        s = geom[4] if len(geom) > 4 else 1.0
        lay = L.Layout(cw, ch, s)
        self.SLOTS = lay.slots
        self.EDGE_LEFT = L.CANVAS_EDGE_L * s / cw
        self.EDGE_RIGHT = 1 - L.CANVAS_EDGE_R * s / cw
        self.FONT = L.CANVAS_FONT * s / ch
        self.STRIP_H = L.CANVAS_STRIP * s / ch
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
        self.push_obs()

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
        self.push_obs()

    def push_obs(self):
        """血條旁資訊畫成透明圖交給 OBS 網頁（跟遊戲畫面一樣大，網頁直接鋪滿）。
        直播時遊戲在不在前景都照樣顯示（主播切到 OBS 調整時，直播畫面不會突然少了資訊）。"""
        if OBS is None:
            return
        if not self.rows:
            OBS.update("canvas", visible=False)
            return
        focused, self.focused = self.focused, True
        try:
            OBS.update("canvas", widget_png(self), visible=True)
        finally:
            self.focused = focused

    @Slot(bool)
    def set_game_focus(self, focused):
        """遊戲切到背景時畫空白（不蓋住其他視窗；畫布本身透明且滑鼠點穿）；回到遊戲再畫回來。"""
        self.focused = focused
        self.update()


def summary_text(s):
    """每場結束的查詢次數通知。"""
    parts = [T("sum_requests", n=s["requests"])]
    if s["throttled"]:
        parts.append(T("sum_throttled", n=s["throttled"]))
    left = []
    if s["minute_remaining"] is not None:
        left.append(T("sum_minute", n=s["minute_remaining"]))
    if s["daily_remaining"] is not None:
        left.append(T("sum_daily", n=s["daily_remaining"]))
    if left:
        parts.append("\n" + T("list_sep").join(left) + T("sum_unit"))
    return "".join(parts)


class TrayNotifier(QObject):
    """每場結束的查詢次數通知。做成主執行緒物件的 slot，偵測執行緒的訊號才會排到主執行緒執行。"""

    def __init__(self, tray):
        super().__init__()
        self.tray = tray

    @Slot(dict)
    def on_summary(self, s):
        self.tray.showMessage(T("tray_match_end"), summary_text(s), QSystemTrayIcon.Information, 8000)


class OverlayController(QObject):
    """開啟／關閉 overlay（偵測執行緒＋懸浮面板＋血條旁畫布），可以重複開關。主執行緒物件。
    第一次使用還沒有個人檔案時，先在背景下載自己這一季的紀錄建立（完成後自動開啟）。"""
    changed = Signal()
    profile_done = Signal(str)        # 背景建立個人檔案完成：錯誤訊息（空字串＝成功）

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.tray = self.mw = None    # main 建好後設定
        self.overlay = self.canvas = self.worker = self.thread = self.notifier = None
        self.busy = False             # 關閉中或建立個人檔案中
        self.building = False         # 建立個人檔案中（首頁按鈕顯示用）
        self.profile_done.connect(self._on_profile_done)

    @property
    def running(self):
        return self.thread is not None and not self.busy

    def set_opacity(self, percent):
        """懸浮面板與血條旁資訊的不透明度（30～100%）；overlay 沒開時下次開啟套用。"""
        v = max(30, min(100, int(percent))) / 100
        for w in (self.overlay, self.canvas):
            if w is not None:
                w.setWindowOpacity(v)

    def start(self):
        """開啟 overlay；回傳錯誤訊息（None＝成功或已在背景處理）。"""
        if self.thread is not None or self.busy:
            return None
        nick = self.cfg.get("my_nick")
        if not nick:
            return T("mw_need_nick")
        try:
            A.set_region(self.cfg.get("region"))
        except A.AdvisorError as e:
            return str(e)
        if not os.path.exists(A.cache_path("profile", nick, f"profile_{nick}.json")):
            return self._build_profile(nick)
        try:
            profile = A.load_profile(nick)
        except (A.AdvisorError, OSError, ValueError) as e:
            return str(e)
        self._launch(nick, profile)
        return None

    def _launch(self, nick, profile):
        """建立懸浮面板、畫布、偵測執行緒並啟動。"""
        overlay = Overlay(self.cfg, profile)
        thread = QThread()
        worker = Worker(nick, profile, self.cfg.get("my_rating"))
        worker.moveToThread(thread)
        thread.started.connect(worker.start)
        worker.status.connect(overlay.on_status)
        overlay.opacity_changed.connect(self.set_opacity)
        worker.me_summary.connect(overlay.on_me)
        worker.waiting.connect(overlay.on_waiting)
        worker.mates_ready.connect(overlay.on_mates)
        worker.my_rating.connect(overlay.on_my_rating)
        worker.profile_updated.connect(overlay.on_profile)
        worker.mate_updated.connect(overlay.on_mate_updated)
        worker.started.connect(overlay.on_started)
        worker.left.connect(overlay.on_left)
        canvas = GameCanvas()   # 唯一一張透明畫布，蓋在遊戲畫面上（像 Epic Pen）
        canvas.blacklist = overlay.blacklist    # 同一份黑名單：懸浮面板標記後，血條旁也會標「雷」
        # 注意：偵測執行緒的訊號一律接到主執行緒物件的 slot（不可接一般函式／lambda，
        # 否則會在偵測執行緒裡操作視窗而卡死）
        worker.sides_ready.connect(canvas.on_sides)
        worker.sides_ready.connect(overlay.on_sides)        # 對手列在懸浮面板，可修改名字
        overlay.refetch_enemy.connect(worker.refetch_enemy)
        overlay.enemy_class.connect(worker.set_enemy_class)
        worker.left.connect(canvas.clear)
        worker.waiting.connect(canvas.clear)
        worker.game_focus.connect(canvas.set_game_focus)
        overlay.refetch.connect(worker.refetch)
        self.notifier = TrayNotifier(self.tray)             # 主執行緒物件：每場結束的通知
        worker.match_summary.connect(self.notifier.on_summary)
        if self.mw is not None:                             # 主視窗首頁的狀態
            worker.status.connect(self.mw.on_status)
            worker.me_summary.connect(self.mw.on_me)
            worker.waiting.connect(self.mw.on_waiting)
            worker.started.connect(self.mw.on_started)
            worker.left.connect(self.mw.on_left)
            worker.mates_ready.connect(self.mw.on_mates)        # 相性表標出這場的隊友／對手職業
            worker.mate_updated.connect(self.mw.on_mate_updated)
            worker.sides_ready.connect(self.mw.on_sides)
        # Qt 的 show() 只在偵測執行緒啟動前呼叫；之後懸浮面板用 ShowWindowAsync 切換、
        # 畫布只重畫內容（Qt 的 show()/hide() 會同步等其他執行緒，和偵測執行緒死結過）
        from solare import capture
        h = capture.find_bdo_window()
        if h:
            x, y, w, hh = capture.client_rect_screen(h)
        else:
            g = QApplication.primaryScreen().geometry()
            x, y, w, hh = g.x(), g.y(), g.width(), g.height()
        canvas.setGeometry(x, y, w, hh)
        canvas.show()                 # 透明、滑鼠點穿、沒資料時什麼都不畫
        overlay.show()
        overlay.set_shown(False)
        self.overlay, self.canvas, self.worker, self.thread = overlay, canvas, worker, thread
        self.set_opacity(self.cfg.get("opacity", 100))
        from solare import capture
        capture.ALLOW_FG.update({int(overlay.winId()), int(canvas.winId())})   # 在懸浮面板上修改時照常偵測
        thread.start()
        self.changed.emit()

    def _build_profile(self, nick):
        """背景下載自己這一季的紀錄、建立個人檔案（約 12 次請求、十幾秒），完成後自動開啟。"""
        import threading
        self.busy = self.building = True
        if self.mw is not None:
            self.mw.on_status(T("mw_building_profile"))

        def work():
            try:
                A.save_profile(A.build_profile(nick, total=600))
                self.profile_done.emit("")
            except Exception as e:          # 任何錯誤都要回到主執行緒，按鈕才不會一直停在「處理中」
                self.profile_done.emit(str(e))
        threading.Thread(target=work, daemon=True).start()
        self.changed.emit()
        return None

    @Slot(str)
    def _on_profile_done(self, err):
        self.busy = self.building = False
        nick = self.cfg.get("my_nick")
        path = A.cache_path("profile", nick, f"profile_{nick}.json")
        if not err and not os.path.exists(path):
            err = T("err_profile_save", path=path)     # 不再自動重建（避免一直重試）
        if err:
            if self.mw is not None:
                self.mw.on_status(T("mw_start_failed", e=err))
            self.changed.emit()
            return
        if self.mw is not None:
            self.mw.show_rule_effects()      # 第一次下載完：先讓使用者看哪些規則對他有效
        err = self.start()
        if err and self.mw is not None:
            self.mw.on_status(T("mw_start_failed", e=err))
        self.changed.emit()

    def stop(self, wait=False):
        """關閉 overlay。wait=False（主視窗按鈕）：不等偵測執行緒，它做完手上的事再收尾；
        wait=True（程式結束）：等它結束。"""
        if self.thread is None or (self.busy and not wait):
            return
        stopping = self.busy          # 已經按過「關閉 overlay」：偵測執行緒正在自己結束
        self.busy = True
        self.overlay.set_shown(False)
        self.canvas.clear()
        if OBS is not None:           # 直播畫面馬上清掉（不等懸浮面板 0.2 秒後的推送，它可能來不及就被刪掉）
            OBS.update("panel", visible=False)
            OBS.update("canvas", visible=False)
        if wait:
            # 執行緒已在結束中就不能再送「等它回應」的呼叫（它的事件迴圈可能已經停了，會一直等）
            if not stopping and self.thread.isRunning():
                QMetaObject.invokeMethod(self.worker, "stop", Qt.BlockingQueuedConnection)
            self.thread.wait(3000)
            return
        self.thread.finished.connect(self._cleanup)
        QMetaObject.invokeMethod(self.worker, "stop", Qt.QueuedConnection)   # 停計時器後自己結束執行緒
        self.changed.emit()

    @Slot()
    def _cleanup(self):
        from solare import capture
        capture.ALLOW_FG.clear()
        for w in (self.overlay, self.canvas):
            w.close()
            w.deleteLater()
        self.worker.deleteLater()
        self.thread.deleteLater()
        self.overlay = self.canvas = self.worker = self.thread = self.notifier = None
        self.busy = False
        self.changed.emit()

    def toggle_blacklist(self, nick):
        """主視窗（複盤）標記／取消標記玩家；overlay 開著時懸浮面板馬上重算。回傳 True＝加入。"""
        added = S.toggle_blacklist(self.cfg.setdefault("blacklist", []), nick, load_config().get("blacklist", []))
        save_config(self.cfg, ["blacklist"])
        if self.overlay is not None:
            self.overlay.recompute()
        return added

    def toggle_panel(self):
        if self.overlay is not None:
            self.overlay.set_shown(not self.overlay.shown)

    def clear_canvas(self):
        if self.canvas is not None:
            self.canvas.clear()


def obs_apply(enabled, port, ctl=None):
    """開／關 OBS 瀏覽器來源（主視窗「直播」頁與啟動時用）→ (網址或 None, 錯誤訊息)。"""
    global OBS
    if OBS is not None and (not enabled or OBS.port != port):
        OBS.stop()
        OBS = None
    if enabled and OBS is None:
        from solare.obs import ObsServer
        try:
            OBS = ObsServer(int(port))
            OBS.start()
        except (OSError, ValueError) as e:
            OBS = None
            return None, T("mw_obs_fail", e=e)
        if ctl is not None and ctl.overlay is not None:     # overlay 已開著：馬上送一次畫面
            ctl.overlay._obs_rect = None
            ctl.overlay.schedule_obs()
            ctl.canvas.push_obs()
    return (f"http://127.0.0.1:{OBS.port}/" if OBS is not None else None), ""


ICON_PATH = os.path.join(os.path.dirname(os.path.abspath(A.__file__)), "app.ico")   # 跟程式一起的資料檔
INSTANCE_MUTEX = "BDO-Solare-Overlay-single-instance"


def app_icon():
    """程式圖示（橘色圓點）：桌面捷徑、主視窗、右下角圖示共用。"""
    if os.path.exists(ICON_PATH):
        return QIcon(ICON_PATH)
    pm = QPixmap(32, 32)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setBrush(QColor("#e5a00d"))
    p.setPen(Qt.NoPen)
    p.drawEllipse(4, 4, 24, 24)
    p.end()
    return QIcon(pm)


def already_running():
    """已經有一個在執行：把它的主視窗叫出來，回傳 True（這個就不再開，避免兩個同時偵測、搶連接埠）。"""
    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
    app_mutex = k32.CreateMutexW(None, False, INSTANCE_MUTEX)
    if k32.GetLastError() != 183:          # ERROR_ALREADY_EXISTS
        globals()["_INSTANCE_HANDLE"] = app_mutex   # 程式結束前一直持有
        return False
    from solare import i18n
    for title in {i18n.MSG["mw_title"][0], i18n.MSG["mw_title"][1]}:
        h = u32.FindWindowW(None, title)
        if h:
            u32.ShowWindowAsync(h, 9)       # SW_RESTORE
            u32.SetForegroundWindow(h)
            break
    return True


APP_LOG_MAX = 1024 * 1024   # app.log 超過這個大小，啟動時只留最後一半


def log_without_console():
    """用圖示（pythonw）開啟時沒有 cmd：訊息與錯誤寫到 cache/debug/app.log，出問題時才查得到。"""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        os.makedirs(os.path.join(A.CACHE_DIR, "debug"), exist_ok=True)
        path = os.path.join(A.CACHE_DIR, "debug", "app.log")
        if os.path.exists(path) and os.path.getsize(path) > APP_LOG_MAX:     # 太大只留最後一段
            with open(path, "rb") as old:
                old.seek(-APP_LOG_MAX // 2, os.SEEK_END)
                tail = old.read()
            with open(path, "wb") as new:
                new.write(tail[tail.find(b"\n") + 1:])
        f = open(path, "a", encoding="utf-8", buffering=1)
        import time
        f.write(f"\n==== {time.strftime('%Y-%m-%d %H:%M:%S')} 啟動 ====\n")
        sys.stdout = sys.stderr = f
    except OSError:
        pass


def make_tray(app, ctl):
    tray = QSystemTrayIcon(app_icon(), app)
    tray.setToolTip(T("mw_title"))
    menu = QMenu()
    menu.addAction(QAction(T("tray_open"), menu, triggered=lambda: ctl.mw.open_window()))
    menu.addAction(QAction(T("tray_toggle"), menu, triggered=ctl.toggle_panel))
    menu.addAction(QAction(T("tray_clear"), menu, triggered=ctl.clear_canvas))
    menu.addAction(QAction(T("tray_quit"), menu, triggered=app.quit))
    tray.setContextMenu(menu)
    # 點一下圖示＝開主視窗（右鍵是選單）
    tray.activated.connect(lambda reason: ctl.mw.open_window()
                           if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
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
    print(f"索拉雷 Overlay 監看中（伺服器 {A.REGION}）…  結束：按 Ctrl+C，或輸入 q 再按 Enter", flush=True)


def main():
    ap = argparse.ArgumentParser(description="索拉雷 Overlay（資料來源：Down Attack）")
    ap.add_argument("nick", nargs="?", help="你的家門名稱（也可以在主視窗「設定」填；記在 config.json）")
    ap.add_argument("--region", help=f"伺服器：{'/'.join(A.REGIONS)}（指定一次後記在 config.json，預設 TW）")
    ap.add_argument("--selftest", action="store_true", help="自我檢查（打包後確認元件都在），結果寫到 selftest.txt")
    a = ap.parse_args()
    if a.selftest:
        from solare import selftest
        sys.exit(selftest.run())
    log_without_console()
    if already_running():
        return
    cfg = load_config()
    try:
        region = A.set_region(a.region or cfg.get("region"))
    except A.AdvisorError as e:
        sys.exit(str(e))
    if a.nick or a.region:
        if a.nick:
            cfg["my_nick"] = a.nick
        cfg["region"] = region
        save_config(cfg, [k for k in ("my_nick", "region") if k in cfg])
    full = A.with_defaults(load_config())   # 補上預設設定欄位，打開 config.json 就知道能調什麼（說明在 config_說明.txt）
    if full != load_config():
        A.write_json(CONFIG_PATH, full, indent=1)
    cfg = full                              # 主視窗與 overlay 共用這一份
    for w in A.apply_settings(cfg):      # 門檻、提醒開關、顯示語言；填錯的欄位提示後用預設值
        print("[設定]", w, flush=True)
    global EXCLUDE_FROM_CAPTURE
    EXCLUDE_FROM_CAPTURE = not cfg.get("show_in_screenshot", False)

    # 工作列顯示本程式的圖示（不是 Python 的）
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BDO.SolareOverlay")
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Microsoft JhengHei UI", 10))
    app.setWindowIcon(app_icon())
    from solare.mainwin import MainWindow
    ctl = OverlayController(cfg)
    obs_cfg = cfg.get("obs") or {}
    if obs_cfg.get("enabled"):
        url, err = obs_apply(True, int(obs_cfg.get("port", 8765)))
        print(f"OBS 瀏覽器來源：{url}（只限本機）" if url else f"[設定] {err}", flush=True)
    tray = make_tray(app, ctl)    # 保留參考，否則圖示會消失
    ctl.tray = tray
    mw = MainWindow(cfg, ctl, save_config, lambda on, port: obs_apply(on, port, ctl),
                    apply_capture_exclusion, me_text,
                    lambda text: tray.showMessage(T("mw_title"), text, QSystemTrayIcon.Information, 6000))
    ctl.mw = mw
    install_console_quit(app)
    mw.open_window()      # 先開主視窗；在首頁按「開啟 overlay」才開始偵測

    code = app.exec()
    ctl.stop(wait=True)
    if OBS is not None:
        OBS.stop()
    sys.exit(code)


if __name__ == "__main__":
    main()
