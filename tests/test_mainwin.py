"""主視窗：頁面建立、提示設定立即生效、診斷資料不含其他玩家資訊與金鑰。（離屏執行，不開視窗）"""
import json
import os
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from solare import __version__
from solare import advisor as A
from solare import mainwin as M


class FakeCtl(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.running = self.busy = False
        self.started = 0

    def start(self):
        self.started += 1
        self.running = True
        self.changed.emit()

    def stop(self):
        self.running = False
        self.changed.emit()

    def toggle_panel(self):
        self.toggled = getattr(self, "toggled", 0) + 1

    def clear_canvas(self):
        self.cleared = getattr(self, "cleared", 0) + 1


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def restore_rules():
    rules, hints = dict(A.RULES), dict(A.HINTS)
    yield
    A.RULES.clear(); A.RULES.update(rules)
    A.HINTS.clear(); A.HINTS.update(hints)


def make(cfg, saved=None):
    saved = saved if saved is not None else []
    ctl = FakeCtl()
    w = M.MainWindow(cfg, ctl, lambda c, keys: saved.append(list(keys)), lambda on, port: (None, ""),
                     lambda widget: None, lambda d: "me", lambda text: None)
    return w, ctl, saved


def test_first_run_opens_settings_and_disables_start(app):
    w, ctl, _ = make({"region": "TW"})
    assert w.pages.count() == 6
    assert w.nav.currentRow() == 1                 # 沒有家門名稱 → 設定頁
    assert not w.btn_toggle.isEnabled()


def test_start_stop_locks_region_and_nick(app):
    w, ctl, _ = make({"region": "TW", "my_nick": "TestUser"})
    assert w.nav.currentRow() == 0
    w.toggle_overlay()
    assert ctl.started == 1 and not w.cb_region.isEnabled() and not w.ed_nick.isEnabled()
    w.toggle_overlay()
    assert w.cb_region.isEnabled() and w.ed_nick.isEnabled()


def test_save_hints_applies_immediately(app, restore_rules):
    cfg = {"region": "TW", "my_nick": "TestUser", "hint_language": "zh-TW"}
    w, ctl, saved = make(cfg)
    w.sp_gap.setValue(200)
    w.sp_zero.setValue(10)
    w.hint_boxes["recent_wr"].setChecked(False)
    w.save_hints()
    assert saved[-1] == ["hints", "rules"]
    assert cfg["rules"]["rating_gap_hard"] == 200 and A.RULES["rating_gap_hard"] == 200
    assert A.RULES["zero_grab_remind"] == pytest.approx(-0.10)
    assert A.HINTS["recent_wr"] is False
    w._fill_hints(A.DEFAULTS["hints"], A.DEFAULTS["rules"])    # 恢復預設值（按儲存前只改畫面）
    assert w.sp_gap.value() == 150 and not w.hint_boxes["recent_wr"].isChecked()
    assert w.hint_boxes["zero_grab"].isChecked() and w.hint_boxes["rating_gap"].isChecked()


def test_save_settings_requires_nick(app):
    cfg = {"region": "TW"}
    w, ctl, saved = make(cfg)
    w.ed_nick.setText("  ")
    w.save_settings()
    assert saved == [] and w.lbl_settings.text() == M.T("mw_nick_empty")


def test_event_category_drops_names():
    assert M.event_category("手動查詢 第2位 → 某某玩家") == "手動查詢"
    assert M.event_category("遊戲不在前景（暫停偵測、隱藏畫布）") == "遊戲不在前景"
    assert M.event_category("teammates 玩家甲 玩家乙") == "teammates"


def test_diagnostics_has_no_other_players_or_key(tmp_path):
    os.makedirs(os.path.join(A.CACHE_DIR, "debug"), exist_ok=True)
    with open(os.path.join(A.CACHE_DIR, "debug", "events.txt"), "w", encoding="utf-8") as f:
        f.write("2026-12-02 10:00:00\tidle\tteammates 玩家甲 玩家乙\n")
    cfg = {"region": "TW", "my_nick": "TestUser", "blacklist": ["玩家丙"], "api_key": "da_live_x"}
    path = M.build_diagnostics(str(tmp_path / "d.zip"), cfg, ["2560x1440 @1"], (0, 0, 2560, 1369))
    with zipfile.ZipFile(path) as z:
        text = z.read("info.json").decode("utf-8") + z.read("events.txt").decode("utf-8")
        info = json.loads(z.read("info.json"))
    for bad in ("玩家甲", "玩家乙", "玩家丙", "TestUser", "da_live_x"):
        assert bad not in text
    assert info["settings"]["region"] == "TW" and info["game_client_rect"] == [0, 0, 2560, 1369]


def test_report_url_has_version():
    url = M.report_url({"region": "TW"}, ["1920x1080 @1"])
    assert url.startswith(M.REPO_URL + "/issues/new?") and __version__ in url


def test_program_quit_is_not_blocked_by_main_window(app):
    """程式結束時 Qt 會送（非使用者操作的）關閉事件；主視窗必須接受，否則 Qt 6 會取消結束。"""
    w, ctl, _ = make({"region": "TW", "my_nick": "TestUser"})
    ctl.running = True                     # overlay 開著時，使用者按 X 只會縮到圖示；但程式結束一定要能關
    assert w.close() is True


def test_api_key_saved_to_config(app):
    cfg = {"region": "TW", "my_nick": "TestUser"}
    w, ctl, saved = make(cfg)
    w.ed_key.setText(" da_live_test123 ")
    w.save_settings()
    assert cfg["api_key"] == "da_live_test123" and "api_key" in saved[-1]


def test_api_key_only_from_config(monkeypatch):
    monkeypatch.setattr(A, "read_config", lambda: {"api_key": " da_live_from_config "})
    monkeypatch.setenv("DA_API_KEY", "da_live_from_env")
    assert A.api_key() == "da_live_from_config"
    monkeypatch.setattr(A, "read_config", lambda: {})
    assert A.api_key() is None                         # 不讀環境變數


def test_panel_and_canvas_buttons_on_home(app):
    w, ctl, _ = make({"region": "TW", "my_nick": "TestUser"})
    assert not w.btn_panel.isEnabled() and not w.btn_clear.isEnabled()     # overlay 沒開：不能按
    w.toggle_overlay()
    assert w.btn_panel.isEnabled() and w.btn_clear.isEnabled()
    w.btn_panel.click()
    w.btn_clear.click()
    assert ctl.toggled == 1 and ctl.cleared == 1


def test_big_data_text_follows_region(app, monkeypatch):
    monkeypatch.setattr(A, "_MATRIX", {"TW": {"mates": {"30:1": {}}, "built": "2026-12-02"}, "NA": {}})
    monkeypatch.setattr(A, "REGION", "TW")
    assert "TW" in M.MainWindow.big_data_text() and "2026-12-02" in M.MainWindow.big_data_text()
    monkeypatch.setattr(A, "REGION", "NA")
    assert M.MainWindow.big_data_text() == M.T("an_big_none", region="NA")


class _FakeQApp:
    quits = 0

    @classmethod
    def instance(cls):
        return cls

    @classmethod
    def quit(cls):
        cls.quits += 1


@pytest.mark.parametrize("setting, answer, expect", [
    ("tray", None, "tray"), ("quit", None, "quit"),
    ("ask", ("tray", False), "tray"), ("ask", ("quit", True), "quit"), ("ask", (None, False), None),
])
def test_close_action(app, monkeypatch, setting, answer, expect):
    cfg = {"region": "TW", "my_nick": "TestUser", "close_action": setting}
    w, ctl, saved = make(cfg)
    hidden = []
    monkeypatch.setattr(w, "hide_to_tray", lambda: hidden.append(1))
    monkeypatch.setattr(w, "ask_close", lambda: answer)
    monkeypatch.setattr(M, "QApplication", _FakeQApp)
    _FakeQApp.quits = 0
    w.user_close()
    assert bool(hidden) == (expect == "tray") and bool(_FakeQApp.quits) == (expect == "quit")
    if answer and answer[1]:                               # 記住我的選擇 → 存進設定、設定頁同步
        assert cfg["close_action"] == answer[0] and saved[-1] == ["close_action"]
        assert w.cb_close.currentData() == answer[0]
    elif setting == "ask":
        assert cfg["close_action"] == "ask"


def test_controller_opacity_clamped(app):
    import app as APP
    from PySide6.QtWidgets import QWidget
    c = APP.OverlayController({})
    c.overlay, c.canvas = QWidget(), None
    c.set_opacity(5)
    assert abs(c.overlay.windowOpacity() - 0.3) < 0.01


def test_overlay_opacity_slider(app, monkeypatch):
    import app as APP
    saved = []
    monkeypatch.setattr(APP, "save_config", lambda c, keys: saved.append(list(keys)))
    o = APP.Overlay({"opacity": 10}, {"nick": "TestUser"})
    assert o.opacity.value() == 30                    # 太低的值拉回下限
    got = []
    o.opacity_changed.connect(got.append)
    o.opacity.setValue(70)
    assert got == [70] and o.cfg["opacity"] == 70 and ["opacity"] in saved
