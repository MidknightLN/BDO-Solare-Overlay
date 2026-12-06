"""OverlayController：第一次使用沒有個人檔案時，背景建立後自動開啟；失敗時恢復可以再按。（離屏、不連網）"""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

import app as APP
from solare import advisor as A


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def wait_until(cond, sec=5):
    end = time.time() + sec
    while time.time() < end and not cond():
        QApplication.processEvents()
        time.sleep(0.01)
    return cond()


def make_ctl(monkeypatch):
    ctl = APP.OverlayController({"region": "TW", "my_nick": "TestUser"})
    launched = []
    monkeypatch.setattr(ctl, "_launch", lambda nick, profile: launched.append((nick, profile)))
    return ctl, launched


def test_first_run_builds_profile_then_starts(qapp, monkeypatch):
    ctl, launched = make_ctl(monkeypatch)
    monkeypatch.setattr(A, "build_profile", lambda nick, total=600: {"nick": nick, "region": "TW"})
    monkeypatch.setattr(A, "save_profile",
                        lambda p: A.write_json(A.cache_path("profile", p["nick"], "x.json"), p))
    assert ctl.start() is None
    assert ctl.busy and ctl.building and not ctl.running
    assert wait_until(lambda: launched)
    assert launched[0][0] == "TestUser" and not ctl.busy and not ctl.building


def test_profile_build_error_resets_busy(qapp, monkeypatch):
    ctl, launched = make_ctl(monkeypatch)

    def boom(nick, total=600):
        raise A.AdvisorError("找不到 API key")
    monkeypatch.setattr(A, "build_profile", boom)
    msgs = []

    class MW:
        def on_status(self, m):
            msgs.append(m)
    ctl.mw = MW()
    ctl.start()
    assert wait_until(lambda: not ctl.busy)
    assert not launched and not ctl.building and "找不到 API key" in msgs[-1]


def test_start_without_nick(qapp):
    ctl = APP.OverlayController({"region": "TW"})
    assert ctl.start() == APP.T("mw_need_nick") and not ctl.busy


def test_unread_enemy_row_still_editable():
    """隊伍欄有一列讀不到名字：補一格空白對手，懸浮面板還是有那一格可以打字查詢。"""
    from types import SimpleNamespace
    from solare import layout as L
    lay = L.Layout(2560, 1369, 1.0)
    w = SimpleNamespace(tracker=SimpleNamespace(layout=lay))
    got = [({"nick": "對手甲", "class": None, "branch": None, "verified": True}, 1600, lay.slots[0]),
           ({"nick": "對手乙", "class": None, "branch": None, "verified": True}, 1650, lay.slots[1] + 0.003)]
    enemy = APP.Worker._fill_unread(w, got)
    assert len(enemy) == 3 and enemy[2][0]["unread"] and enemy[2][0]["nick"] == "" and enemy[2][2] == lay.slots[2]
    assert [e[0]["nick"] for e in enemy[:2]] == ["對手甲", "對手乙"]
    texts = [t for t, _, _ in APP.card_segments(enemy[2][0], None)]
    assert any("讀不到名字" in t for t in texts)


def test_toggle_blacklist_from_main_window(monkeypatch):
    disk = {"blacklist": ["手動加的"]}
    monkeypatch.setattr(APP, "load_config", lambda: dict(disk))
    monkeypatch.setattr(APP, "save_config", lambda cfg, keys: disk.update({k: list(cfg[k]) for k in keys}))
    ctl = APP.OverlayController({"region": "TW"})
    assert ctl.toggle_blacklist("雷隊友") is True
    assert disk["blacklist"] == ["手動加的", "雷隊友"]
    assert ctl.toggle_blacklist("雷隊友") is False and disk["blacklist"] == ["手動加的"]
