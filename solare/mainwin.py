"""主視窗：左側選單＋頁面（首頁、設定、提示、直播、關於）。

- 程式啟動先開這個視窗；在首頁按「開啟 overlay」才開始偵測（OverlayController 負責開關）
- 關閉視窗＝縮到右下角圖示，overlay 繼續執行；結束程式在圖示右鍵選單
- 視窗設成不出現在截圖裡（蓋在遊戲上時不會被當成遊戲畫面讀取）
- 視窗顯示／隱藏用 Windows 的 ShowWindowAsync（跟 overlay 懸浮面板一樣，不用 Qt 的 show()/hide()，
  避免跟偵測執行緒互相等待）；Qt 的 show() 只在程式啟動、偵測執行緒還沒開始前呼叫一次
- 背景執行緒（測試連線）一律用 signal 回到主執行緒更新畫面
"""
import ctypes
import json
import os
import platform
import re
import sys
import threading
import time
import urllib.parse
import webbrowser
import zipfile

from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis
from PySide6.QtCore import QDate, QObject, QSize, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QFrame, QScrollArea, QSizePolicy, QComboBox, QDateEdit, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QMenu, QMessageBox,
                               QProgressBar, QPushButton, QSpinBox, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from solare import __version__
from solare import advisor as A
from solare import analysis as AN
from solare import i18n
from solare import session
from solare.i18n import t as T

SW_HIDE, SW_RESTORE = 0, 9
REPO_URL = "https://github.com/MidknightLN/BDO-Solare-Overlay"
LANG_NAMES = {"zh-TW": "繁體中文", "en": "English"}
CLOSE_ACTIONS = ("ask", "tray", "quit")      # 按右上角 X：每次詢問／縮到右下角／結束程式
HINT_KEYS = ("blacklist", "rating_gap", "zero_grab", "alt_class", "recent_wr", "opp_high", "opp_low", "opp_alt")


# ---------------------------------------------------------------- 不依賴畫面的工具函式（可單獨測試）
def test_connection(region, nick, key):
    """用指定的 key 查一次自己（1 次請求）→ (成功?, 顯示文字)。"""
    if not key:
        return False, T("mw_test_nokey")
    if not nick:
        return False, T("mw_nick_empty")
    try:
        d = A.api_get(f"/players/{region}/{urllib.parse.quote(nick)}", {"limit": 1}, key=key)
    except A.AdvisorError as e:
        code = getattr(e, "code", None)
        if code in (401, 403):
            return False, T("mw_test_badkey")
        if code == 404:
            return False, T("mw_test_nonick", nick=nick)
        return False, T("mw_test_err", e=e)
    r = d.get("rank_rating")
    return True, (T("mw_test_ok", nick=nick, r=r) if r else T("mw_test_ok_norating", nick=nick))


def event_category(text):
    """events.txt 的一行說明 → 只留類別（第一個詞），去掉後面可能出現的玩家名字。"""
    return re.split(r"[\s：:→（(，,]", text.strip(), maxsplit=1)[0]


def build_diagnostics(path, cfg, screens=(), game_rect=None):
    """匯出診斷資料（zip）：版本、系統、設定（不含黑名單與家門名稱）、事件紀錄（只留時間、狀態、類別）。
    不含 API key、其他玩家的名字（判斷紀錄、OCR 紀錄、遇過的人名、場次快取都不放）。"""
    safe_cfg = {k: v for k, v in cfg.items() if k not in ("blacklist", "my_nick", "api_key", "pos")}
    cache_counts = {}
    try:
        for name in os.listdir(A.CACHE_DIR):
            kind = name.split("_")[0].split(".")[0]
            cache_counts[kind] = cache_counts.get(kind, 0) + 1
    except OSError:
        pass
    info = {
        "version": __version__,
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "settings": safe_cfg,
        "api_key_set": bool(A.api_key()),
        "screens": list(screens),
        "game_client_rect": list(game_rect) if game_rect else None,
        "cache_files": cache_counts,
        "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    events = []
    try:
        with open(os.path.join(A.CACHE_DIR, "debug", "events.txt"), encoding="utf-8") as f:
            for line in f.read().splitlines()[-2000:]:
                parts = line.split("\t")
                if len(parts) >= 3:
                    events.append("\t".join([parts[0], parts[1], event_category(parts[2])]))
    except OSError:
        pass
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("info.json", json.dumps(info, ensure_ascii=False, indent=1))
        z.writestr("events.txt", "\n".join(events))
    return path


def report_url(cfg, screens=()):
    """GitHub 回報頁網址，預先帶入版本、伺服器、語言、解析度與要附的東西。"""
    body = "\n".join([
        f"- 版本 Version: {__version__}",
        f"- 伺服器 Server: {cfg.get('region', 'TW')}",
        f"- 顯示語言 Display language: {cfg.get('hint_language', 'zh-TW')}",
        f"- 螢幕 Screen: {', '.join(screens)}",
        "- 遊戲解析度、視窗模式、介面大小 Game resolution / window mode / UI scale: ",
        "",
        "發生了什麼 What happened:",
        "",
        "怎麼重現 How to reproduce:",
        "",
        "請附上 Please attach: 3 張遊戲截圖（排隊、進場後語音頻道、雙方對戰訊息）＋診斷資料 zip；不要附 API key",
    ])
    return f"{REPO_URL}/issues/new?" + urllib.parse.urlencode({"body": body})


# ---------------------------------------------------------------- 主視窗
class _Bridge(QObject):
    tested = Signal(bool, str)
    synced = Signal(int, str)          # 同步完成：場數、錯誤訊息（空字串＝成功）


GOOD, BAD = QColor("#2e9d4f"), QColor("#d9534f")


class NumItem(QTableWidgetItem):
    """表格儲存格：顯示文字、依數值排序。"""

    def __init__(self, text, value=0, color=None):
        super().__init__(text)
        self.value = value
        self.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        if color is not None:
            self.setForeground(color)

    def __lt__(self, other):
        return self.value < getattr(other, "value", 0)


def signed_color(v):
    return GOOD if v > 0.005 else BAD if v < -0.005 else None


def trend_text(tr):
    """目前分段的傷害/分 vs 比它低的所有場次、vs 前一段 → 一句話（例：有達到 1700 分以前的平均，但比 1600 分段低 12%）。"""
    if not tr:
        return ""
    k = lambda v: f"{v / 1000:.1f}k"
    parts = []
    if tr["below"]:
        b, avg, rel = tr["below"]
        parts.append((rel >= 0, T("bd_below_up" if rel >= 0 else "bd_below_down", b=b, v=k(avg), p=f"{abs(rel):.0%}")))
    if tr["prev"]:
        b, avg, rel = tr["prev"]
        parts.append((rel >= 0, T("bd_prev_up" if rel >= 0 else "bd_prev_down", b=b, v=k(avg), p=f"{abs(rel):.0%}")))
    head = T("bd_head", b=tr["band"], n=tr["n"], v=k(tr["dpm"]))
    if not parts:
        return head + T("bd_no_compare")
    text = parts[0][1]
    if len(parts) == 2:
        text += T("bd_but" if parts[0][0] != parts[1][0] else "bd_and") + parts[1][1]
    few = T("bd_few") if tr["n"] < AN.BAND_MIN_GAMES else ""
    return head + text + few


def make_table(headers):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    t.horizontalHeader().setStretchLastSection(True)
    return t


class FitChartView(QChartView):
    """建議大小固定：QChartView 的建議大小會跟著圖表目前大小長（上限螢幕 2/3），放在可捲動的頁面裡會越撐越高、
    出現捲軸；固定後只用視窗剩下的空間，貼合視窗。"""

    def sizeHint(self):
        return QSize(400, 250)


class FitTabs(QTabWidget):
    """建議大小固定（同 FitChartView）：分頁裡的表格只用視窗剩下的高度，放不下時在表格裡捲動，不撐出整頁捲軸。"""

    def sizeHint(self):
        return QSize(400, 300)


def fit_rows(t, n):
    """表格固定高度剛好放得下 n 列（含標題列與橫向捲軸）。"""
    h = t.horizontalHeader().sizeHint().height() + n * t.verticalHeader().defaultSectionSize()
    t.setFixedHeight(h + 2 * t.frameWidth() + t.horizontalScrollBar().sizeHint().height())


CURRENT_BG = QColor(255, 200, 0)         # 相性表裡這場的隊友／對手職業：職業名稱那一格的底色（數值格不上色，綠／紅字才看得清楚）
CURRENT_FG = QColor(0, 0, 0)


def class_item(cls, branch, value):
    """職業欄：記下 (職業, 分支)，對這場的隊友／對手時用。"""
    it = NumItem(A.class_label(cls, branch), value)
    it.setData(Qt.UserRole, (cls, branch))
    return it


def mark_rows(t, keys, tip):
    """表格第一欄記的 (職業, 分支) 在 keys 裡的列：職業名稱那一格上黃底，整列字加粗。"""
    for i in range(t.rowCount()):
        first = t.item(i, 0)
        on = first is not None and first.data(Qt.UserRole) in keys
        if first is not None:
            first.setBackground(CURRENT_BG if on else QBrush())
            first.setForeground(CURRENT_FG if on else QBrush())
        for j in range(t.columnCount()):
            it = t.item(i, j)
            if it is not None:
                f = it.font()
                f.setBold(on)
                it.setFont(f)
                it.setToolTip(tip if on else "")


def fill_table(t, rows, sortable=True):
    """rows：每列 [NumItem, …]。"""
    t.setSortingEnabled(False)
    t.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, item in enumerate(row):
            t.setItem(i, j, item)
    t.setSortingEnabled(sortable)




class MainWindow(QWidget):
    def __init__(self, cfg, ctl, save_config, obs_apply, exclude_capture, me_text, notify):
        """cfg：跟 overlay 共用的設定（寫回一律用 save_config(cfg, keys)）
        ctl：OverlayController（running／busy／start()／stop()，changed 訊號）
        obs_apply(enabled, port) → (網址或 None, 錯誤訊息)；exclude_capture(widget)：不出現在截圖裡
        me_text(d)：自己資訊的一行文字；notify(text)：右下角圖示的通知"""
        super().__init__()
        self.cfg, self.ctl = cfg, ctl
        self.save_config, self.obs_apply = save_config, obs_apply
        self.exclude_capture, self.me_text, self.notify = exclude_capture, me_text, notify
        self._shown_once = False
        self._told_tray = False
        self.bridge = _Bridge()
        self.bridge.tested.connect(self.on_tested)
        self.bridge.synced.connect(self.on_synced)
        self._an_ms = None             # 對戰分析用的場次（第一次打開該頁才讀）
        self._mate_cards = []          # 這場的隊友（進場時讀到的）
        self._current = {"mates": set(), "enemies": set()}     # 相性表要標出的這場隊友／對手職業
        self.setWindowTitle(T("mw_title"))
        self.resize(760, 520)

        self.nav = QListWidget()
        self.nav.setFixedWidth(130)
        self.nav.setMinimumHeight(60)
        self.pages = QStackedWidget()
        for key, page in (("mw_nav_home", self._home()), ("mw_nav_settings", self._settings()),
                          ("mw_nav_hints", self._hints()), ("mw_nav_analysis", self._analysis()),
                          ("mw_nav_obs", self._obs()), ("mw_nav_about", self._about())):
            self.nav.addItem(T(key))
            if key == "mw_nav_analysis":
                self.analysis_row = self.pages.count()
            # 每頁放進可捲動區域：視窗可以縮到任意大小（高縮放比例的小螢幕也一樣），放不下時出現捲軸
            area = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
            area.setWidget(page)
            self.pages.addWidget(area)
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.currentRowChanged.connect(self._on_page)
        lay = QHBoxLayout(self)
        lay.addWidget(self.nav)
        lay.addWidget(self.pages, 1)
        self.nav.setCurrentRow(0 if cfg.get("my_nick") else 1)   # 第一次使用：直接到設定頁

        self.api_timer = QTimer(self, interval=2000, timeout=self._refresh_api)   # 只在視窗開著時跑
        ctl.changed.connect(self.on_ctl_changed)
        self.on_ctl_changed()

    # ---------------------------------------------------------------- 顯示／隱藏
    def open_window(self):
        if not self._shown_once:
            self._shown_once = True
            self.show()
            self.exclude_capture(self)
        else:
            hwnd = int(self.winId())
            ctypes.windll.user32.ShowWindowAsync(hwnd, SW_RESTORE)
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        self._refresh_api()
        self.api_timer.start()

    def hide_to_tray(self):
        ctypes.windll.user32.ShowWindowAsync(int(self.winId()), SW_HIDE)
        self.api_timer.stop()
        if self.ctl.running and not self._told_tray:
            self._told_tray = True
            self.notify(T("mw_to_tray"))

    def closeEvent(self, e):
        """按 X：依「設定」頁的「按右上角 X 時」（config.json 的 close_action）縮到右下角或結束程式，
        預設每次詢問。程式結束（圖示「結束」、Ctrl+C）時 Qt 也會送關閉事件給每個視窗，
        那種（非使用者操作）一律接受，否則 Qt 6 會取消結束。"""
        if not e.spontaneous():
            e.accept()
            return
        e.ignore()
        self.user_close()

    def user_close(self):
        action = self.cfg.get("close_action", "ask")
        if action not in CLOSE_ACTIONS:
            action = "ask"
        if action == "ask":
            action, remember = self.ask_close()
            if action is None:                     # 取消
                return
            if remember:
                self.cfg["close_action"] = action
                self.save_config(self.cfg, ["close_action"])
                self.cb_close.setCurrentIndex(CLOSE_ACTIONS.index(action))
        if action == "tray":
            self.hide_to_tray()
        else:
            QApplication.instance().quit()

    def ask_close(self):
        """詢問：縮到右下角／結束程式／取消 → (動作或 None, 是否記住)。"""
        box = QMessageBox(self)
        box.setWindowTitle(T("mw_title"))
        box.setText(T("mw_close_q"))
        b_tray = box.addButton(T("mw_close_tray"), QMessageBox.AcceptRole)
        b_quit = box.addButton(T("mw_close_quit"), QMessageBox.DestructiveRole)
        box.addButton(T("mw_cancel"), QMessageBox.RejectRole)
        remember = QCheckBox(T("mw_close_remember"))
        box.setCheckBox(remember)
        box.exec()
        clicked = box.clickedButton()
        action = "tray" if clicked is b_tray else "quit" if clicked is b_quit else None
        return action, remember.isChecked()

    # ---------------------------------------------------------------- 首頁
    def _home(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        title = QLabel(T("mw_title"))
        title.setStyleSheet("font-size: 20px; font-weight: bold;")
        self.btn_toggle = QPushButton()
        self.btn_toggle.setMinimumHeight(48)
        self.btn_toggle.setStyleSheet("font-size: 16px;")
        self.btn_toggle.clicked.connect(self.toggle_overlay)
        # overlay 開著時才能用：手動顯示／隱藏遊戲上的懸浮面板、清掉血條旁資訊（右下角圖示選單也有）
        self.btn_panel = QPushButton(T("tray_toggle"))
        self.btn_panel.clicked.connect(lambda: self.ctl.toggle_panel())
        self.btn_clear = QPushButton(T("tray_clear"))
        self.btn_clear.clicked.connect(lambda: self.ctl.clear_canvas())
        tools = QHBoxLayout()
        tools.addWidget(self.btn_panel)
        tools.addWidget(self.btn_clear)
        tools.addStretch(1)
        self.lbl_state = QLabel()
        self.lbl_status = QLabel(wordWrap=True)
        self.lbl_me = QLabel(wordWrap=True)
        self.lbl_api = QLabel()
        self.lbl_key = QLabel(T("mw_no_key"), styleSheet="color: #d9534f;")
        self.lbl_err = QLabel(wordWrap=True, styleSheet="color: #d9534f;")
        lay.addWidget(title)
        lay.addWidget(self.btn_toggle)
        lay.addLayout(tools)
        for x in (self.lbl_state, self.lbl_status, self.lbl_err, self.lbl_me, self.lbl_api, self.lbl_key):
            lay.addWidget(x)
        lay.addStretch(1)
        lay.addWidget(QLabel(T("source"), styleSheet="color: gray;"))
        self._init_me()
        return w

    def _init_me(self):
        """overlay 還沒開時也顯示自己的資訊（本機場次快取，不花 API）。"""
        nick = self.cfg.get("my_nick")
        if not nick:
            return
        try:
            from solare import history, session
            ms, _ = history.cached(nick)
            self.on_me(session.my_summary(nick, ms, self.cfg.get("my_rating")))
        except Exception:
            pass

    def toggle_overlay(self):
        self.lbl_err.clear()
        if self.ctl.running:
            self.ctl.stop()
        else:
            err = self.ctl.start()
            if err:
                self.lbl_err.setText(T("mw_start_failed", e=err))
        self.on_ctl_changed()

    @Slot()
    def on_ctl_changed(self):
        nick_ok = bool(self.cfg.get("my_nick"))
        if self.ctl.busy:
            self.btn_toggle.setText(T("mw_building") if getattr(self.ctl, "building", False) else T("mw_stopping"))
            self.btn_toggle.setEnabled(False)
        else:
            self.btn_toggle.setText(T("mw_stop") if self.ctl.running else T("mw_start"))
            self.btn_toggle.setEnabled(nick_ok)
        if not self.ctl.running:
            self.lbl_state.setText(T("mw_state_stopped"))
            self.lbl_status.setText("" if nick_ok else T("mw_need_nick"))
        elif self.lbl_state.text() in ("", T("mw_state_stopped")):
            self.lbl_state.setText(T("mw_state_idle"))
        self.lbl_key.setVisible(not A.api_key())
        self.btn_panel.setEnabled(self.ctl.running)
        self.btn_clear.setEnabled(self.ctl.running)
        locked = self.ctl.running or self.ctl.busy
        self.cb_region.setEnabled(not locked)
        self.ed_nick.setEnabled(not locked)
        self.lbl_locked.setVisible(locked)

    @Slot(str)
    def on_status(self, msg):
        self.lbl_status.setText(msg)

    @Slot(dict)
    def on_me(self, d):
        self.lbl_me.setText(self.me_text(d))

    @Slot()
    def on_waiting(self):
        self.lbl_state.setText(T("mw_state_waiting"))

    @Slot()
    def on_started(self):
        self.lbl_state.setText(T("mw_state_match"))

    @Slot()
    def on_left(self):
        self.lbl_state.setText(T("mw_state_idle"))
        self._mate_cards = []
        self._current = {"mates": set(), "enemies": set()}
        self._mark_current()

    @Slot(list, list, str)
    def on_mates(self, mates, ratings, err):
        """進場時讀到的隊友：相性表標出他們的職業。"""
        self._mate_cards = list(mates)
        self._mark_mates()

    @Slot(int, dict, object)
    def on_mate_updated(self, idx, card, rating):
        """改名重查後的隊友換掉那一位再標一次。"""
        if 0 <= idx < len(self._mate_cards):
            self._mate_cards[idx] = card
            self._mark_mates()

    def _mark_mates(self):
        self._current["mates"] = {(c["class"], c["branch"]) for c in self._mate_cards if c.get("class") is not None}
        self._mark_current()

    @Slot(list, list, tuple, str)
    def on_sides(self, mine, enemy, geom, mine_side):
        """開打後雙方：相性表標出這場的隊友與對手職業。"""
        key = lambda rows: {(c["class"], c["branch"]) for c, _, _ in rows
                            if c.get("class") is not None and not c.get("me")}
        self._current = {"mates": key(mine), "enemies": key(enemy)}
        self._mark_current()

    def _mark_current(self):
        mark_rows(self.tb_mates, self._current["mates"], T("an_current_mate"))
        mark_rows(self.tb_enemies, self._current["enemies"], T("an_current_enemy"))

    def _refresh_api(self):
        n = A._stats.get("daily_remaining")
        self.lbl_api.setText(T("mw_api_left", n=n) if n is not None else T("mw_api_unknown"))

    # ---------------------------------------------------------------- 設定
    def _settings(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        if not self.cfg.get("my_nick"):
            lay.addWidget(QLabel(T("mw_welcome"), wordWrap=True, styleSheet="color: #e5a00d;"))
        form = QFormLayout()
        self.cb_region = QComboBox()
        self.cb_region.addItems(list(A.REGIONS))
        self.cb_region.setCurrentText(self.cfg.get("region", "TW"))
        self.ed_nick = QLineEdit(self.cfg.get("my_nick", ""))
        self.cb_lang = QComboBox()
        for code in i18n.LANGS:
            self.cb_lang.addItem(LANG_NAMES.get(code, code), code)
        self.cb_lang.setCurrentIndex(max(0, list(i18n.LANGS).index(self.cfg.get("hint_language", "zh-TW"))
                                         if self.cfg.get("hint_language") in i18n.LANGS else 0))
        self.ed_key = QLineEdit(A.api_key() or "")
        self.ed_key.setEchoMode(QLineEdit.Password)
        show = QCheckBox(T("mw_key_show"))
        show.toggled.connect(lambda on: self.ed_key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        key_row = QHBoxLayout()
        key_row.addWidget(self.ed_key, 1)
        key_row.addWidget(show)
        form.addRow(T("mw_region"), self.cb_region)
        form.addRow(T("mw_nick"), self.ed_nick)
        form.addRow(T("mw_lang"), self.cb_lang)
        self.cb_close = QComboBox()
        for a in CLOSE_ACTIONS:
            self.cb_close.addItem(T("mw_close_" + a), a)
        cur = self.cfg.get("close_action", "ask")
        self.cb_close.setCurrentIndex(CLOSE_ACTIONS.index(cur) if cur in CLOSE_ACTIONS else 0)
        form.addRow(T("mw_close_label"), self.cb_close)
        form.addRow(T("mw_key"), key_row)
        lay.addLayout(form)
        lay.addWidget(QLabel(T("mw_key_help"), wordWrap=True, styleSheet="color: gray;"))
        self.lbl_locked = QLabel(T("mw_locked"), wordWrap=True, styleSheet="color: gray;")
        lay.addWidget(self.lbl_locked)
        btns = QHBoxLayout()
        self.btn_test = QPushButton(T("mw_test"))
        self.btn_test.clicked.connect(self.run_test)
        save = QPushButton(T("mw_save"))
        save.clicked.connect(self.save_settings)
        btns.addWidget(self.btn_test)
        btns.addWidget(save)
        btns.addStretch(1)
        lay.addLayout(btns)
        self.lbl_settings = QLabel(wordWrap=True)
        lay.addWidget(self.lbl_settings)
        lay.addStretch(1)
        return w

    def run_test(self):
        self.btn_test.setEnabled(False)
        self.lbl_settings.setText(T("mw_testing"))
        region, nick, key = self.cb_region.currentText(), self.ed_nick.text().strip(), self.ed_key.text().strip()
        threading.Thread(target=lambda: self.bridge.tested.emit(*test_connection(region, nick, key)),
                         daemon=True).start()

    @Slot(bool, str)
    def on_tested(self, ok, text):
        self.btn_test.setEnabled(True)
        self.lbl_settings.setText(text)

    def save_settings(self):
        nick = self.ed_nick.text().strip()
        if not nick:
            self.lbl_settings.setText(T("mw_nick_empty"))
            return
        lang_changed = self.cb_lang.currentData() != self.cfg.get("hint_language", "zh-TW")
        keys = ["hint_language", "close_action"]
        self.cfg["hint_language"] = self.cb_lang.currentData()
        self.cfg["close_action"] = self.cb_close.currentData()
        if not (self.ctl.running or self.ctl.busy):
            if nick != self.cfg.get("my_nick") or self.cb_region.currentText() != self.cfg.get("region"):
                self.cfg.pop("my_rating", None)        # 換人或換伺服器：之前讀到的分數不適用
                self._an_ms = None                     # 對戰分析、大數據相性表改讀新伺服器／新家門的資料
            self.cfg["my_nick"], self.cfg["region"] = nick, self.cb_region.currentText()
            keys += ["my_nick", "region"]
            A.set_region(self.cfg["region"])
        key = self.ed_key.text().strip()
        if key and key != self.cfg.get("api_key"):
            self.cfg["api_key"] = key                 # 存在 config.json（不上傳；匯出診斷資料時會去掉）
            keys.append("api_key")
        self.save_config(self.cfg, keys)
        self.lbl_settings.setText(T("mw_saved_lang") if lang_changed else T("mw_saved"))
        self._init_me()
        self.on_ctl_changed()

    # ---------------------------------------------------------------- 提示
    def _hints(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel(T("mw_hints_head"), wordWrap=True))
        self.sp_gap = QSpinBox(minimum=0, maximum=2000, singleStep=10)
        self.sp_opp = QSpinBox(minimum=0, maximum=2000, singleStep=10)
        self.sp_zero = QDoubleSpinBox(minimum=0, maximum=50, decimals=0, suffix=" %")
        self.sp_recent = QDoubleSpinBox(minimum=0, maximum=100, decimals=0, suffix=" %")
        self.sp_alt = QSpinBox(minimum=min(A.ALT_MAX_RANGE), maximum=max(A.ALT_MAX_RANGE))
        self.cb_class = QCheckBox(T("mw_rule_class_score"))
        # 每種提示一列：勾選 | 門檻說明 | 門檻值（沒勾的提示門檻不能改）；對手分數兩項共用一個門檻、對手練角用隊友練角的門檻
        spins = {"rating_gap": self.sp_gap, "zero_grab": self.sp_zero, "alt_class": self.sp_alt,
                 "recent_wr": self.sp_recent, "opp_high": self.sp_opp}
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self.hint_boxes = {}
        for row, k in enumerate(HINT_KEYS):
            cb = QCheckBox(T(f"mw_hint_{k}"))
            self.hint_boxes[k] = cb
            grid.addWidget(cb, row, 0)
            if k in spins or k in ("opp_low", "opp_alt"):
                grid.addWidget(QLabel(T(f"mw_th_{k}"), styleSheet="color: gray;"), row, 1, Qt.AlignRight)
            if k in spins:
                grid.addWidget(spins[k], row, 2)
        lay.addLayout(grid)
        self._spin_links = [(sp, [self.hint_boxes[k]] + ([self.hint_boxes["opp_low"]] if k == "opp_high" else []))
                            for k, sp in spins.items()]
        for cb in self.hint_boxes.values():
            cb.toggled.connect(self._sync_spins)
        lay.addWidget(self.cb_class)
        btns = QHBoxLayout()
        save = QPushButton(T("mw_save"))
        save.clicked.connect(self.save_hints)
        reset = QPushButton(T("mw_defaults"))
        reset.clicked.connect(lambda: self._fill_hints(A.DEFAULTS["hints"], A.DEFAULTS["rules"]))
        btns.addWidget(save)
        btns.addWidget(reset)
        btns.addStretch(1)
        lay.addLayout(btns)
        self.lbl_hints = QLabel()
        lay.addWidget(self.lbl_hints)
        lay.addStretch(1)
        self._fill_hints(A.HINTS, A.RULES)
        return w

    def _fill_hints(self, hints, rules):
        for k, cb in self.hint_boxes.items():
            cb.setChecked(bool(hints.get(k, True)))
        self.sp_gap.setValue(int(rules["rating_gap_hard"]))
        self.sp_opp.setValue(int(rules["opp_gap"]))
        self.sp_zero.setValue(round(-rules["zero_grab_remind"] * 100))   # -0.05 → 「低 5 % 才提醒」
        self.sp_recent.setValue(round(rules["recent_low"] * 100))
        self.cb_class.setChecked(bool(rules["class_score"]))
        self.sp_alt.setValue(int(rules["alt_max"]))
        self._sync_spins()

    def _sync_spins(self):
        """門檻只在對應的提示有勾時能改。"""
        for sp, boxes in self._spin_links:
            sp.setEnabled(any(b.isChecked() for b in boxes))

    def hint_values(self):
        hints = {k: cb.isChecked() for k, cb in self.hint_boxes.items()}
        rules = {"rating_gap_hard": self.sp_gap.value(), "opp_gap": self.sp_opp.value(),
                 "zero_grab_remind": -self.sp_zero.value() / 100, "recent_low": self.sp_recent.value() / 100,
                 "class_score": self.cb_class.isChecked(), "alt_max": self.sp_alt.value()}
        return hints, rules

    def save_hints(self):
        hints, rules = self.hint_values()
        self.cfg["hints"] = {**(self.cfg.get("hints") or {}), **hints}
        self.cfg["rules"] = {**(self.cfg.get("rules") or {}), **rules}
        self.save_config(self.cfg, ["hints", "rules"])
        # 立即生效（偵測執行緒每次判斷都讀 A.RULES／A.HINTS）；顯示語言維持目前的，重開程式才換
        A.apply_settings({**self.cfg, "hint_language": i18n.LANG})
        self.lbl_hints.setText(T("mw_hints_saved"))

    # ---------------------------------------------------------------- 對戰分析
    def _analysis(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        top = QHBoxLayout()
        self.btn_sync = QPushButton(T("an_sync"))
        self.btn_sync.clicked.connect(self.run_sync)
        self.pb_sync = QProgressBar(maximumWidth=160, visible=False)
        self.pb_sync.setRange(0, 0)                 # 不知道要幾頁：顯示忙碌動畫
        self.lbl_sync = QLabel()
        top.addWidget(self.btn_sync)
        top.addWidget(self.pb_sync)
        top.addWidget(self.lbl_sync, 1)
        filt = QHBoxLayout()
        self.cb_an_class = QComboBox(sizeAdjustPolicy=QComboBox.AdjustToContents)   # 職業名稱不被切掉
        self.cb_an_class.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)        # 視窗縮小時改出現捲軸，不擠掉字
        self.sp_an_rating = QSpinBox(minimum=0, maximum=4000, singleStep=50, specialValueText=T("an_any"))
        self.de_from = QDateEdit(calendarPopup=True, displayFormat="yyyy-MM-dd")
        self.de_to = QDateEdit(calendarPopup=True, displayFormat="yyyy-MM-dd")
        dates = QHBoxLayout()                       # 日期另起一行：視窗不寬時篩選列不會撐出橫向捲軸
        for row, xs in ((filt, (self.cb_an_class, QLabel(T("an_min_rating")), self.sp_an_rating)),
                        (dates, (QLabel(T("an_from")), self.de_from, QLabel(T("an_to")), self.de_to))):
            for x in xs:
                row.addWidget(x)
            row.addStretch(1)
        self.cb_an_class.currentIndexChanged.connect(self.refresh_analysis)
        self.sp_an_rating.valueChanged.connect(self.refresh_analysis)
        self.de_from.dateChanged.connect(self.refresh_analysis)
        self.de_to.dateChanged.connect(self.refresh_analysis)
        self.lbl_overview = QLabel(wordWrap=True, styleSheet="font-size: 14px;")
        self.lbl_big = QLabel(wordWrap=True, styleSheet="color: gray;")     # 大數據相性表：依設定的伺服器
        self.chart = QChart()
        self.chart.legend().hide()
        self.chart.setTitle(T("an_chart_title"))
        self.chart_view = FitChartView(self.chart)
        self.chart_view.setRenderHint(QPainter.Antialiasing)
        self.chart_view.setMinimumHeight(200)
        self.tb_rules = make_table([T("an_col_rule"), T("an_col_when"), T("an_col_n"), T("an_col_wr"), T("an_col_base"),
                                    T("an_col_diff"), T("an_col_adj"), T("an_col_verdict"), T("an_col_hint")])
        cols = [T("an_col_class"), T("an_col_n"), T("an_col_wr"), T("an_col_diff"), T("an_col_big"), T("an_col_adj"),
                T("an_col_conf")]
        self.tb_mates, self.tb_enemies = make_table(cols), make_table(cols)
        self.tb_zero = make_table([T("an_col_case"), T("an_col_n"), T("an_col_wr"), T("an_col_diff")])
        self.tb_session = make_table([T("an_col_case"), T("an_col_n"), T("an_col_wr"), T("an_col_diff")])
        self.tabs = FitTabs()
        self.tabs.addTab(self.chart_view, T("an_tab_chart"))       # 走勢圖自己一頁：圖和表格都能用到整個高度
        for key, table, help_key in (("an_tab_rules", self.tb_rules, "an_rules_help"),
                                     ("an_tab_mates", self.tb_mates, "an_mates_help"),
                                     ("an_tab_enemies", self.tb_enemies, "an_enemies_help"),
                                     ("an_tab_zero", self.tb_zero, None),
                                     ("an_tab_session", self.tb_session, "an_session_help")):
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 4, 0, 0)
            if help_key:
                bl.addWidget(QLabel(T(help_key, m=AN.SESSION_GAP_MIN, t=f"{A.RULES['zero_grab_remind']:+.0%}"),
                                    wordWrap=True, styleSheet="color: gray;"))
            bl.addWidget(table)
            self.tabs.addTab(box, T(key))
            if key == "an_tab_rules":
                self.tab_rules = box
        self.tabs.addTab(self._bands_tab(), T("an_tab_bands"))
        self.tabs.addTab(self._review_tab(), T("an_tab_review"))
        lay.addLayout(top)
        lay.addLayout(filt)
        lay.addLayout(dates)
        lay.addWidget(self.lbl_overview)
        lay.addWidget(self.lbl_big)
        lay.addWidget(self.tabs, 1)
        return w

    def _bands_tab(self):
        """分段：依開打前分數每 100 分一段，看傷害、控場等的趨勢（最上面一句講目前分段跟以前比）。"""
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 4, 0, 0)
        bl.addWidget(QLabel(T("bd_help", n=AN.BAND_MIN_GAMES), wordWrap=True, styleSheet="color: gray;"))
        self.lbl_bands = QLabel(wordWrap=True, styleSheet="font-size: 14px;")
        bl.addWidget(self.lbl_bands)
        self.tb_bands = make_table([T("bd_col_band"), T("an_col_n"), T("bd_col_min"), T("rv_col_dpm"), T("bd_col_ccm"), T("bd_col_d"),
                                    T("bd_col_mate_d"), T("bd_col_taken"), T("bd_col_opp"), T("an_col_wr")])
        bl.addWidget(self.tb_bands, 1)
        return box

    def _fill_bands(self, ms, nick):
        rows = AN.rating_bands(ms, nick)
        latest = max(ms, key=lambda m: m["record_no"], default=None)
        band = AN.band_of(AN.pre_rating(latest, nick)) if latest else None
        self.lbl_bands.setText(trend_text(AN.band_trend(rows, band)) if band is not None else "")
        gray = QColor("gray")
        out = []
        for r in rows:
            few = r["n"] < AN.BAND_MIN_GAMES
            col = gray if few else None
            num = lambda v, f: "-" if v is None else f.format(v)
            out.append([NumItem(f"{r['band']}–{r['band'] + AN.BAND - 1}" + (" ◀" if r["band"] == band else ""), r["band"], col),
                        NumItem(str(r["n"]), r["n"], col),
                        NumItem(num(r["avg_min"], "{:.1f}"), r["avg_min"] or 0, col),
                        NumItem(num(r["dpm"], "{:,.0f}"), r["dpm"] or 0, col),
                        NumItem(num(r["ccm"], "{:.2f}"), r["ccm"] or 0, col),
                        NumItem(num(r["d"], "{:.2f}"), r["d"] or 0, col),
                        NumItem(num(r["mate_d"], "{:.1f}"), r["mate_d"] or 0, col),
                        NumItem(num(r["taken"], "{:,.0f}"), r["taken"] or 0, col),
                        NumItem(num(r["opp"], "{:.0f}"), r["opp"] or 0, col),
                        NumItem(num(r["wr"], "{:.0%}"), r["wr"] or 0, col)])
        fill_table(self.tb_bands, out, False)

    def _review_tab(self):
        """複盤：上面每場一列（結論），點一場在下面看每個人這場 vs 他自己同職業平常的數字。"""
        from solare import review as RV
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 4, 0, 0)
        bl.addWidget(QLabel(T("rv_help", n=RV.FETCH_N, k=RV.MIN_GAMES, lo=f"{-RV.LOW:.0%}", d=RV.MORE_DEATHS),
                            wordWrap=True, styleSheet="color: gray;"))
        self.lbl_review = QLabel(wordWrap=True)
        bl.addWidget(self.lbl_review)
        self.tb_rv_matches = make_table([T("rv_col_time"), T("rv_col_result"), T("bd_col_band"), T("rv_col_me"),
                                         T("rv_col_me_all"), T("rv_col_verdict")])
        self.tb_rv_detail = make_table([T("rv_col_side"), T("rv_col_name"), T("an_col_class"), T("bd_col_band"),
                                        T("rv_col_dpm"), T("rv_col_norm"), T("rv_col_rel"), T("rv_col_norm_all"),
                                        T("rv_col_rel_all"), T("rv_col_kd"), T("rv_col_cc"),
                                        T("rv_col_share"), T("rv_col_alive"), T("rv_col_order"),
                                        T("rv_col_dpm_alive")])
        self.tb_rv_matches.itemSelectionChanged.connect(self._show_review)
        self.tb_rv_detail.setContextMenuPolicy(Qt.CustomContextMenu)      # 右鍵：事後標記／取消標記這位玩家
        self.tb_rv_detail.customContextMenuRequested.connect(self._review_menu)
        bl.addWidget(self.tb_rv_matches, 1)
        bl.addWidget(self.tb_rv_detail)
        fit_rows(self.tb_rv_detail, 6)          # 一場固定 6 人：剛好放得下，其餘高度給場次列表
        self._rv = []
        return box

    REVIEW_MAX = 100      # 複盤列表最多幾場（最新的）

    def _fill_review(self, ms, nick):
        from solare import review as RV
        from solare import survival
        store = RV.load()
        surv = survival.load()
        mine = self._an_ms or []
        recent = sorted(ms, key=lambda m: m["record_no"], reverse=True)[:self.REVIEW_MAX]
        self._rv = [(m, RV.review_match(m, nick, mine, store, surv)) for m in recent]
        rows = []
        for i, (m, rv) in enumerate(self._rv):
            me = next((r for r in rv if r["side"] == "me"), None)
            rel = me["rel"] if me else None
            rel_all = me["rel_all"] if me else None
            band = me["stats"]["band"] if me else None
            low = [r for r in rv if r["side"] in ("me", "mate") and r["flag"] == "low"]
            if not any(r["side"] == "mate" and RV.enough(r["norm"]) for r in rv) and rel is None:
                verdict = T("rv_v_nodata")
            elif low:
                verdict = T("rv_v_low", who="、".join(T("rv_you") if r["side"] == "me" else r["nick"] for r in low))
            else:
                verdict = T("rv_v_ok")
            item = NumItem(AN.local_time(m).strftime("%m-%d %H:%M"), m["record_no"])
            item.setData(Qt.UserRole, i)
            rows.append([item,
                         NumItem(f"{T('rv_win') if m['is_winner'] else T('rv_loss')} {m.get('vary_rank_rating') or 0:+d}",
                                 m.get("vary_rank_rating") or 0, GOOD if m["is_winner"] else BAD),
                         NumItem("-" if band is None else str(band), band or 0),
                         NumItem("-" if rel is None else f"{rel:+.0%}", -9 if rel is None else rel,
                                 None if rel is None else signed_color(rel)),
                         NumItem("-" if rel_all is None else f"{rel_all:+.0%}", -9 if rel_all is None else rel_all,
                                 None if rel_all is None else signed_color(rel_all)),
                         NumItem(verdict, len(low), BAD if low else None)])
        fill_table(self.tb_rv_matches, rows)
        self.tb_rv_matches.sortItems(0, Qt.DescendingOrder)
        sm = RV.summary([m for m, _ in self._rv], nick, mine, store)

        def part(k, label):
            v = sm[k]
            if not v["n"]:
                return T("rv_sum_none", who=label)
            return T("rv_sum", who=label, rel=f"{v['rel']:+.0%}", dd=f"{v['dd']:+.1f}", low=v["low"], n=v["n"])
        self.lbl_review.setText(T("rv_sum_head", n=len(self._rv)) + part("me", T("rv_you")) + "｜" + part("mate", T("rv_mates")))
        latest = max(ms, key=lambda m: m["record_no"], default=None)
        band = AN.band_of(AN.pre_rating(latest, nick)) if latest else None
        trend = AN.band_trend(AN.rating_bands(ms, nick), band) if band is not None else None
        if trend:
            self.lbl_review.setText(trend_text(trend) + "\n" + self.lbl_review.text())
        fill_table(self.tb_rv_detail, [])

    def _show_review(self):
        from solare import review as RV
        sel = self.tb_rv_matches.selectedItems()
        if not sel:
            return
        i = self.tb_rv_matches.item(sel[0].row(), 0).data(Qt.UserRole)
        if i is None or i >= len(self._rv):
            return
        side_text = {"me": T("rv_you"), "mate": T("rv_mate"), "enemy": T("rv_enemy")}
        black = self.cfg.get("blacklist", [])
        rows = []
        for j, r in enumerate(self._rv[i][1]):
            s, n, na = r["stats"], r["norm"], r["norm_all"]

            def norm_text(n):
                if n is None:
                    return T("rv_no_norm")
                if not RV.enough(n):
                    return T("rv_few", n=n["n"])
                return f"{n['dpm'] / 1000:.1f}k"
            kd = f"{s['k']}/{s['d']}" + (f"（{n['k']:.1f}/{n['d']:.1f}）" if RV.enough(n) else "")
            color = BAD if r["flag"] == "low" else GOOD if r["flag"] == "high" else None
            a = r["alive"]
            if a:
                alive_text = f"{int(a['alive']) // 60}:{int(a['alive']) % 60:02d}（{a['share']:.0%}）"
                rounds_tip = T("rv_rounds", r="、".join(f"{int(x) // 60}:{int(x) % 60:02d}" for x in a["rounds"]))
                dpa = a["dpm_alive"]
            else:
                alive_text, rounds_tip, dpa = "-", "", None
            alive_item = NumItem(alive_text, a["share"] if a else -1)
            alive_item.setToolTip(rounds_tip)
            order = a.get("order") if a else None
            order_item = NumItem(" ".join(str(o or 0) for o in order) if order else "-",
                                 sum(o == 1 for o in order) if order else -1)     # 依第一個倒下（1）的次數排序
            order_item.setToolTip(T("rv_order_tip"))
            pct = lambda v: NumItem("-" if v is None else f"{v:+.0%}", -9 if v is None else v,
                                    None if v is None else signed_color(v))
            name = NumItem(T("rv_black_name", nick=r["nick"]) if r["side"] != "me" and session.is_blacklisted(r["nick"], black)
                           else r["nick"], j, color)
            name.setData(Qt.UserRole, (r["nick"], r["side"]))
            rows.append([NumItem(side_text[r["side"]], j), name,
                         NumItem(A.class_label(*s["cls"]), j),
                         NumItem("-" if s["band"] is None else str(s["band"]), s["band"] or 0),
                         NumItem(f"{s['dpm'] / 1000:.1f}k", s["dpm"]),
                         NumItem(norm_text(n), n["dpm"] if RV.enough(n) else 0), pct(r["rel"]),
                         NumItem(norm_text(na), na["dpm"] if RV.enough(na) else 0), pct(r["rel_all"]),
                         NumItem(kd, s["d"], BAD if r["dd"] is not None and r["dd"] >= RV.MORE_DEATHS else None),
                         NumItem(str(s["cc"]), s["cc"]), NumItem(f"{s['share']:.0%}", s["share"]),
                         alive_item, order_item, NumItem("-" if dpa is None else f"{dpa / 1000:.1f}k", dpa or 0)])
        fill_table(self.tb_rv_detail, rows, False)

    def _review_menu(self, pos):
        """複盤明細右鍵：把這場的隊友或對手加入／移出黑名單（不用當下在懸浮面板按）。"""
        it = self.tb_rv_detail.itemAt(pos)
        name = self.tb_rv_detail.item(it.row(), 1) if it else None
        nick, side = (name.data(Qt.UserRole) or (None, None)) if name else (None, None)
        if not nick or side == "me":
            return
        black = session.is_blacklisted(nick, self.cfg.get("blacklist", []))
        menu = QMenu(self)
        act = menu.addAction(T("rv_unmark" if black else "rv_mark", nick=nick))
        if menu.exec(self.tb_rv_detail.viewport().mapToGlobal(pos)) is act:
            added = self.ctl.toggle_blacklist(nick)
            self.notify(T("marked_msg" if added else "unmarked", nick=nick))
            self._show_review()

    @Slot(int)
    def _on_page(self, row):
        if row == self.analysis_row:
            if self._an_ms is None:
                self.load_analysis()

    def load_analysis(self):
        """讀本機場次快取（不花 API），更新職業選單與日期範圍。"""
        nick = self.cfg.get("my_nick")
        if not nick:
            self.lbl_sync.setText(T("an_no_nick"))
            self._an_ms = []
            return
        from solare import history
        self._an_ms, _ = history.cached(nick)
        widgets = (self.cb_an_class, self.sp_an_rating, self.de_from, self.de_to)
        for x in widgets:
            x.blockSignals(True)
        keep = self.cb_an_class.currentData()
        self.cb_an_class.clear()
        self.cb_an_class.addItem(T("an_class_all"), None)
        for (c, b), n in AN.my_classes(self._an_ms, nick):
            self.cb_an_class.addItem(f"{A.class_label(c, b)}（{n}）", (c, b))
        i = self.cb_an_class.findData(keep)
        self.cb_an_class.setCurrentIndex(max(i, 0))
        if self._an_ms:
            days = [AN.game_day(m) for m in self._an_ms]
            lo, hi = min(days), max(days)
            self.de_from.setDate(QDate(lo.year, lo.month, lo.day))
            self.de_to.setDate(QDate(hi.year, hi.month, hi.day))
        for x in widgets:
            x.blockSignals(False)
        if not self._an_ms:
            self.lbl_sync.setText(T("an_no_data"))
        self.refresh_analysis()

    def analysis_filtered(self):
        f, t = self.de_from.date(), self.de_to.date()
        from datetime import date
        return AN.filter_matches(self._an_ms or [], self.cfg.get("my_nick"), self.cb_an_class.currentData(),
                                 self.sp_an_rating.value() or None,
                                 date(f.year(), f.month(), f.day()), date(t.year(), t.month(), t.day()))

    def refresh_analysis(self, *_):
        if self._an_ms is None:
            return
        nick = self.cfg.get("my_nick")
        ms = self.analysis_filtered()
        ov = AN.overview(ms, nick)
        self.lbl_big.setText(self.big_data_text())
        text = T("an_overview", n=ov["n"], w=ov["w"], l=ov["n"] - ov["w"],
                 wr=f"{ov['wr']:.0%}" if ov["wr"] is not None else "-", pts=f"{ov['pts']:+d}")
        top = AN.peak(self._an_ms, nick)            # 整季（不受上方篩選影響）
        if top:
            now = AN.overview(self._an_ms, nick)["series"]
            text += T("an_peak", r=top[0], d=top[1].strftime("%m/%d"), now=now[-1][1] if now else "-")
        self.lbl_overview.setText(text)
        self._draw_chart(ov["series"])
        base = ov["wr"] or 0
        self._fill_rules(ms, nick)
        self._fill_bands(ms, nick)
        self._fill_review(ms, nick)
        lv = {"low": T("an_conf_low"), "mid": T("an_conf_mid"), "high": T("an_conf_high")}
        for table, side in ((self.tb_mates, "allies"), (self.tb_enemies, "enemies")):
            fill_table(table, [[class_item(r["cls"], r["branch"], -1 if r["adj"] is None else r["adj"]),
                                NumItem(str(r["n"]), r["n"]),
                                NumItem("-" if r["wr"] is None else f"{r['wr']:.0%}", r["wr"] or 0),
                                NumItem("-" if r["diff"] is None else f"{r['diff']:+.0%}", r["diff"] or 0,
                                        None if r["diff"] is None else signed_color(r["diff"])),
                                NumItem("-" if r["big"] is None else f"{r['big']:+.0%}", r["big"] or 0,
                                        None if r["big"] is None else signed_color(r["big"])),
                                NumItem("-" if r["adj"] is None else f"{r['adj']:+.1%}", -1 if r["adj"] is None else r["adj"],
                                        None if r["adj"] is None else signed_color(r["adj"])),
                                NumItem(lv[r["level"]], r["conf"])]
                               for r in AN.class_table(ms, nick, side)])
        self._mark_current()
        z = AN.zero_grab(ms, nick)
        fill_table(self.tb_zero, [self._rate_row(T("an_" + k), *z[k], base) for k in ("zero", "grab")], False)
        fill_table(self.tb_session, [self._rate_row(T("an_session_row", a=a, b=b) if b < 999
                                                    else T("an_session_row_last", a=a), n, w, base)
                                     for (a, b), n, w in AN.sessions(ms)], False)

    def _fill_rules(self, ms, nick):
        verdict = {"effective": (T("an_v_effective"), BAD), "none": (T("an_v_none"), None),
                   "few": (T("an_v_few"), QColor("gray"))}
        order = {"effective": 0, "none": 1, "few": 2}
        rows = []
        for r in AN.rule_effects(ms, nick):
            v_text, v_color = verdict[r["verdict"]]
            hint = A.HINTS.get(r["key"])
            rows.append([
                NumItem(T("an_r_" + r["key"], g=A.RULES["rating_gap_hard"]), order[r["verdict"]]),
                NumItem(T("an_when_" + r["when"]), r["when"] == "match"),
                NumItem(str(r["n"]), r["n"]),
                NumItem(f"{r['wr']:.0%}" if r["n"] else "-", r["wr"] or 0),
                NumItem(f"{r['base']:.0%}", r["base"]),
                NumItem(f"{r['diff']:+.0%}" if r["n"] else "-", r["diff"], signed_color(r["diff"]) if r["n"] else None),
                NumItem(f"{r['adj']:+.1%}" if r["n"] else "-", r["adj"], signed_color(r["adj"]) if r["n"] else None),
                NumItem(v_text, order[r["verdict"]], v_color),
                NumItem("—" if hint is None else T("an_hint_on") if hint else T("an_hint_off"), bool(hint)),
            ])
        # 練角：隊友當時的近期場次來自回補結果（tools.backfill_alt）與 overlay 的判斷紀錄，對回勝負；另列大數據同門檻的結果比對
        mine = AN.alt_effect(ms, nick, AN.read_decisions(), counts=AN.load_alt_counts(nick))
        if mine:
            v_text, v_color = verdict[mine["verdict"]]
            hint = A.HINTS.get("alt_class")
            rows.append([
                NumItem(T("an_r_alt_class", a=A.RULES["alt_max"]), order[mine["verdict"]]),
                NumItem(T("an_when_pre"), False),
                NumItem(str(mine["n"]), mine["n"]),
                NumItem(f"{mine['wr']:.0%}" if mine["n"] else "-", mine["wr"] or 0),
                NumItem(f"{mine['base']:.0%}", mine["base"]),
                NumItem(f"{mine['diff']:+.0%}" if mine["n"] else "-", mine["diff"], signed_color(mine["diff"]) if mine["n"] else None),
                NumItem(f"{mine['adj']:+.1%}" if mine["n"] else "-", mine["adj"], signed_color(mine["adj"]) if mine["n"] else None),
                NumItem(v_text, order[mine["verdict"]], v_color),
                NumItem(T("an_hint_on") if hint else T("an_hint_off"), bool(hint)),
            ])
        big = A.alt_big()
        if big:
            base = big["wr"] - big["diff"]
            hint = A.HINTS.get("alt_class")
            rows.append([
                NumItem(T("an_r_alt_class", a=A.RULES["alt_max"]), 0),
                NumItem(T("an_when_pre"), False),
                NumItem(str(big["n"]), big["n"]),
                NumItem(f"{big['wr']:.0%}", big["wr"]),
                NumItem(f"{base:.0%}", base),
                NumItem(f"{big['diff']:+.0%}", big["diff"], signed_color(big["diff"])),
                NumItem(f"{big['diff']:+.1%}", big["diff"], signed_color(big["diff"])),
                NumItem(T("an_v_big"), 0, BAD),
                NumItem(T("an_hint_on") if hint else T("an_hint_off"), bool(hint)),
            ])
        fill_table(self.tb_rules, rows)
        self.tb_rules.sortItems(0, Qt.AscendingOrder)       # 有效的排最前面

    def show_rule_effects(self):
        """第一次建立個人檔案後：直接打開「對戰分析 → 規則效果」。"""
        self._an_ms = None
        self.nav.setCurrentRow(self.analysis_row)
        if self._an_ms is None:
            self.load_analysis()
        self.tabs.setCurrentWidget(self.tab_rules)
        self.open_window()
        self.notify(T("an_first_done"))

    @staticmethod
    def big_data_text():
        """大數據相性表的來源：依「設定」頁選的伺服器；那個伺服器還沒有表時說明只看自己的紀錄。"""
        m = A.class_matrix()
        if m.get("mates"):
            return T("an_big_src", region=A.REGION, date=m.get("built", "?"))
        return T("an_big_none", region=A.REGION)

    @staticmethod
    def _rate_row(label, n, w, base):
        wr = w / n if n else 0
        d = wr - base if n else 0
        return [NumItem(label), NumItem(str(n), n), NumItem(f"{wr:.0%}" if n else "-", wr),
                NumItem(f"{d:+.0%}" if n else "-", d, signed_color(d) if n else None)]

    def _draw_chart(self, series):
        self.chart.removeAllSeries()
        for ax in self.chart.axes():
            self.chart.removeAxis(ax)
        if len(series) < 2:
            return
        # 橫軸用「第幾場」：API 的季初場次日期不可靠（有些被記成之後的日期），場次編號的順序才可靠
        line = QLineSeries()
        for i, (_, r) in enumerate(series, 1):
            line.append(i, r)
        self.chart.addSeries(line)
        ax_x = QValueAxis(labelFormat="%d", tickCount=6)
        ax_x.setRange(1, len(series))
        rs = [r for _, r in series]
        ax_y = QValueAxis(labelFormat="%d")
        ax_y.setRange(min(rs) - 20, max(rs) + 20)
        self.chart.addAxis(ax_x, Qt.AlignBottom)
        self.chart.addAxis(ax_y, Qt.AlignLeft)
        line.attachAxis(ax_x)
        line.attachAxis(ax_y)

    def run_sync(self):
        nick = self.cfg.get("my_nick")
        if not nick:
            self.lbl_sync.setText(T("an_no_nick"))
            return
        self.btn_sync.setEnabled(False)
        self.pb_sync.setVisible(True)
        self.lbl_sync.setText(T("an_syncing"))

        def work():
            from solare import history
            try:
                ms, _ = history.update(nick)
                self.bridge.synced.emit(len(ms), "")
            except Exception as e:          # 任何錯誤都要回到主執行緒，按鈕才會恢復
                self.bridge.synced.emit(0, str(e))
        threading.Thread(target=work, daemon=True).start()

    @Slot(int, str)
    def on_synced(self, n, err):
        self.btn_sync.setEnabled(True)
        self.pb_sync.setVisible(False)
        self.lbl_sync.setText(T("an_sync_failed", e=err) if err else T("an_synced", n=n))
        if not err:
            self.load_analysis()

    # ---------------------------------------------------------------- 直播
    def _obs(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        obs = self.cfg.get("obs") or {}
        self.cb_obs = QCheckBox(T("mw_obs_enable"))
        self.cb_obs.setChecked(bool(obs.get("enabled")))
        self.sp_port = QSpinBox(minimum=1024, maximum=65535)
        self.sp_port.setValue(int(obs.get("port", 8765)))
        row = QHBoxLayout()
        row.addWidget(QLabel(T("mw_obs_port")))
        row.addWidget(self.sp_port)
        apply = QPushButton(T("mw_obs_apply"))
        apply.clicked.connect(self.apply_obs)
        row.addWidget(apply)
        row.addStretch(1)
        self.lbl_obs = QLabel(wordWrap=True)
        self.lbl_obs.setTextInteractionFlags(Qt.TextSelectableByMouse)
        btns = QHBoxLayout()
        self.btn_copy = QPushButton(T("mw_obs_copy"))
        self.btn_copy.clicked.connect(self.copy_obs)
        self.btn_open = QPushButton(T("mw_obs_open"))
        self.btn_open.clicked.connect(lambda: webbrowser.open(self.obs_url))
        btns.addWidget(self.btn_copy)
        btns.addWidget(self.btn_open)
        btns.addStretch(1)
        for x in (self.cb_obs,):
            lay.addWidget(x)
        lay.addLayout(row)
        lay.addWidget(self.lbl_obs)
        lay.addLayout(btns)
        lay.addWidget(QLabel(T("mw_obs_steps"), wordWrap=True, styleSheet="color: gray;"))
        lay.addStretch(1)
        self.obs_url = None
        self._show_obs(f"http://127.0.0.1:{self.sp_port.value()}/" if obs.get("enabled") else None, "")
        return w

    def _show_obs(self, url, err):
        self.obs_url = url
        self.lbl_obs.setText(err or (T("mw_obs_on", url=url) if url else T("mw_obs_off")))
        self.btn_copy.setEnabled(bool(url))
        self.btn_open.setEnabled(bool(url))

    def apply_obs(self):
        enabled, port = self.cb_obs.isChecked(), self.sp_port.value()
        url, err = self.obs_apply(enabled, port)
        self.cfg["obs"] = {"enabled": enabled and url is not None, "port": port}
        self.save_config(self.cfg, ["obs"])
        self._show_obs(url, err)

    def copy_obs(self):
        if self.obs_url:
            QGuiApplication.clipboard().setText(self.obs_url)
            self.lbl_obs.setText(T("mw_obs_on", url=self.obs_url) + "　" + T("mw_obs_copied"))

    # ---------------------------------------------------------------- 關於
    def _about(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel(T("mw_title"), styleSheet="font-size: 18px; font-weight: bold;"))
        lay.addWidget(QLabel(T("mw_version", v=__version__)))
        lay.addWidget(QLabel(T("mw_about_text"), wordWrap=True))
        lay.addWidget(QLabel(T("source")))
        lay.addSpacing(12)
        lay.addWidget(QLabel(T("mw_report_help"), wordWrap=True, styleSheet="color: gray;"))
        btns = QHBoxLayout()
        rep = QPushButton(T("mw_report"))
        rep.clicked.connect(lambda: webbrowser.open(report_url(self.cfg, self._screens())))
        exp = QPushButton(T("mw_export"))
        exp.clicked.connect(self.export_diag)
        btns.addWidget(rep)
        btns.addWidget(exp)
        btns.addStretch(1)
        lay.addLayout(btns)
        self.lbl_about = QLabel(wordWrap=True)
        self.lbl_about.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.lbl_about)
        lay.addStretch(1)
        return w

    @staticmethod
    def _screens():
        out = []
        for s in QGuiApplication.screens():
            g = s.geometry()
            r = s.devicePixelRatio()
            out.append(f"{round(g.width() * r)}x{round(g.height() * r)} @{r:g}")
        return out

    def export_diag(self):
        default = os.path.join(os.path.expanduser("~"), "Desktop",
                               f"solare_diagnostics_{time.strftime('%Y%m%d_%H%M')}.zip")
        path, _ = QFileDialog.getSaveFileName(self, T("mw_export"), default, "Zip (*.zip)")
        if not path:
            return
        rect = None
        try:
            from solare import capture
            h = capture.find_bdo_window()
            rect = capture.client_rect_screen(h) if h else None
        except Exception:
            pass
        try:
            build_diagnostics(path, self.cfg, self._screens(), rect)
            self.lbl_about.setText(T("mw_exported", path=path))
        except OSError as e:
            self.lbl_about.setText(T("mw_export_failed", e=e))
