"""MatchTracker 狀態機：用腳本化的偵測結果模擬各種情境（不需要真的截圖或 OCR）。"""
import pytest

from solare import detector as d


class Script:
    """每個 tick 的偵測結果：bars / waiting / 面板名字 / 隊伍欄。"""

    def __init__(self, monkeypatch, frames):
        self.frames, self.i = frames, 0
        monkeypatch.setattr(d, "bars_present", lambda img: self.cur.get("bars", True))
        monkeypatch.setattr(d, "is_waiting", lambda img: self.cur.get("wait", False))
        monkeypatch.setattr(d, "find_names_region", lambda img: (0.7, 0.1, 0.8, 0.2)
                            if self.cur.get("panel", True) else None)
        monkeypatch.setattr(d, "read_names", lambda img, me: self.cur.get("names", []))
        monkeypatch.setattr(d, "read_side", lambda img, region: self.cur.get(
            "left" if region == d.SIDE_LEFT else "right", []))
        self.rating_reads = 0

        def fake_rating(grab):
            self.rating_reads += 1
            return self.cur.get("my_rating")
        monkeypatch.setattr(d, "read_my_rating", fake_rating)

    def run(self, tracker):
        events = []
        for self.i, self.cur in enumerate(self.frames):
            events += [(self.i, e) for e in tracker.tick(lambda region: None)]
        return events


def kinds(events):
    return [e[0] for _, e in events]


W = {"wait": True}
SIDES_L = [("隊友A", 0.45), ("隊友B", 0.506), ("me", 0.562)]
SIDES_R = [("敵A", 0.45), ("敵B", 0.506), ("敵C", 0.562)]
GO = {"wait": False, "left": SIDES_L, "right": SIDES_R}   # 真的開打：等待文字消失、隊伍欄出現


def test_waiting_after_first_frame_without_text(monkeypatch):
    # 剛進場第一張還沒出現等待文字（淡入）→ 仍要進入等待
    ev = Script(monkeypatch, [{"wait": False}, W, W]).run(d.MatchTracker("me"))
    assert "waiting" in kinds(ev)


def test_single_blip_is_not_start(monkeypatch):
    frames = [W, W, {"wait": False}, W, W]
    ev = Script(monkeypatch, frames).run(d.MatchTracker("me"))
    assert "started" not in kinds(ev)


def test_start_after_two_misses(monkeypatch):
    frames = [W, W, GO, GO]
    ev = Script(monkeypatch, frames).run(d.MatchTracker("me"))
    assert kinds(ev)[-1] == "started"


def test_closing_voice_panel_is_not_start(monkeypatch):
    # 使用者回報（2026-12-01 00:52）：關掉語音頻道時等待文字讀不到，被誤判開打、主面板被收起。
    # 隊伍欄沒出現就不算開打，繼續等待（主面板留著）
    frames = [W, W] + [{"wait": False}] * 8 + [W]
    ev = Script(monkeypatch, frames).run(d.MatchTracker("me"))
    assert "started" not in kinds(ev)
    ev2 = Script(monkeypatch, [W, W] + [{"wait": False}] * 5 + [GO, GO]).run(d.MatchTracker("me"))
    assert kinds(ev2)[-1] == "started"            # 之後真的開打仍會偵測到


def test_leave_needs_8_misses(monkeypatch):
    t = d.MatchTracker("me")
    base = [W, GO, GO]
    ev7 = Script(monkeypatch, base + [{"bars": False}] * 7).run(t)
    assert "left" not in kinds(ev7)
    t2 = d.MatchTracker("me")
    ev8 = Script(monkeypatch, base + [{"bars": False}] * 8).run(t2)
    assert kinds(ev8)[-1] == "left"


def test_late_teammate_still_resolved(monkeypatch):
    # 第一位隊友一開始就在；第二位第 12 個 tick 才進頻道
    a = {"wait": True, "names": ["天乙"]}
    ab = {"wait": True, "names": ["天乙", "甲乙丙丁戊己"]}
    ev = Script(monkeypatch, [a] * 12 + [ab] * 3).run(d.MatchTracker("me"))
    reports = [e[1] for _, e in ev if e[0] == "teammates"]
    assert reports[0] == [["天乙"]]
    assert {s for g in reports[-1] for s in g} == {"天乙", "甲乙丙丁戊己"}


def test_seen_once_is_reported(monkeypatch):
    # 隊友自動進頻道、下一秒就手動退出：只出現一張也要回報
    frames = [{"wait": True, "names": ["A1"]}, {"wait": True, "names": ["A1", "B2"]},
              {"wait": True, "names": ["A1"]}, {"wait": True, "names": ["A1"]}]
    ev = Script(monkeypatch, frames).run(d.MatchTracker("me"))
    reports = [e[1] for _, e in ev if e[0] == "teammates"]
    assert reports[0] == [["A1"]] and {s for g in reports[-1] for s in g} == {"A1", "B2"}


def test_new_spelling_is_reported(monkeypatch):
    # 第一張讀成錯字，之後讀到正確寫法 → 要再回報一次，讓 API 能查到正確的
    frames = [{"wait": True, "names": ["甲庚丙丁戊己"]}, {"wait": True, "names": ["甲乙丙丁戊己"]},
              {"wait": True, "names": ["甲乙丙丁戊己"]}]
    ev = Script(monkeypatch, frames).run(d.MatchTracker("me"))
    reports = [e[1] for _, e in ev if e[0] == "teammates"]
    assert len(reports) == 2 and any("甲乙丙丁戊己" in g for g in reports[1])


def test_panel_keeps_reading_until_done(monkeypatch):
    calls = []
    t = d.MatchTracker("me")
    s = Script(monkeypatch, [{"wait": True}] * 6)
    monkeypatch.setattr(d, "read_names", lambda img, me: calls.append(1) or ["A1", "B2"])
    s.frames = [{"wait": True}] * 3
    s.run(t)
    assert len(calls) == 3            # 還沒被告知查到 → 持續讀
    t.teammates_done()
    s.frames = [{"wait": True}] * 3
    s.run(t)
    assert len(calls) == 3            # 告知兩位都查到 → 不再 OCR


def test_panel_missing_reported_once(monkeypatch):
    ev = Script(monkeypatch, [{"wait": True, "panel": False}] * 12).run(d.MatchTracker("me"))
    assert kinds(ev).count("panel_missing") == 1


def test_my_rating_read_outside_arena_only_on_change(monkeypatch):
    out = {"bars": False}
    frames = [out] * 3 + [{"bars": False, "my_rating": 1592}] * 6 + [{"bars": False, "my_rating": 1625}] * 3
    s = Script(monkeypatch, frames)
    ev = s.run(d.MatchTracker("me"))
    assert [e[1] for _, e in ev if e[0] == "my_rating"] == [1592, 1625]
    assert s.rating_reads == len(frames) // d.MY_RATING_EVERY   # 每 3 秒才看一次


def test_my_rating_not_read_in_arena(monkeypatch):
    s = Script(monkeypatch, [W] * 6 + [{"wait": False, "my_rating": 1592}] * 6)
    s.run(d.MatchTracker("me"))
    assert s.rating_reads == 0


def test_sides_after_start_excludes_me(monkeypatch):
    L = [("甲乙丙丁戊己", 0.45), ("天乙", 0.50), ("QZ0XSta「", 0.56)]  # OCR 讀錯的自己也要排除
    R = [("阿丙", 0.45), ("敵方丙", 0.50), ("路人", 0.56)]
    frames = [W, {"wait": False, "left": L, "right": R}, {"wait": False, "left": L, "right": R}] + [{"left": L, "right": R}] * 3
    ev = Script(monkeypatch, frames).run(d.MatchTracker("QZOXStar"))
    sides = [e for _, e in ev if e[0] == "sides"][0]
    assert [r[0] for r in sides[1]] == ["甲乙丙丁戊己", "天乙"]
    assert [r[0] for r in sides[2]] == ["阿丙", "敵方丙", "路人"]
    assert sides[3] == "left"


def test_side_vote_one_player_per_row():
    # 實際讀到的寫法（2026-11-30 23:50）：同一列多種錯字，不可變成多出來的人
    v = d.SideVote()
    v.add([("東南西北", .450), ("春夏秋冬晴雨風雪霜", .506), ("WXYYTII", .562), ("東南西北-一", .451)])
    v.add([("東南西北", .449), ("春夏秋冬晴霧風雪霜", .506), ("WXYYVI", .562), ("春夏秋冬晴雨風雪霜", .506)])
    v.add([("東南西北", .449), ("WXYYTII", .562), ("聊天文字", .60)])
    rows = v.result()
    assert [r[0] for r in rows] == ["東南西北", "春夏秋冬晴雨風雪霜", "WXYYTII"]
    assert "WXYYVI" in rows[2][2]           # 錯字留作 API 備用寫法
    assert v.ready()


def test_clean_name():
    assert d.clean_name("東南西北-一") == "東南西北"
    assert d.clean_name("WXYYTⅡ") == "WXYYTII"
    assert d.clean_name("小一") == "小一"        # 正常的「一」結尾不能被砍


def test_my_team_on_right(monkeypatch):
    # 實際遇到的情況（2026-11-30 22:06）：自己在右邊（黑色太陽）那隊
    L = [("敵方甲", 0.45), ("BlDNdnipe", 0.50), ("KuMeTo日向", 0.56)]
    R = [("隊友丙", 0.45), ("BOreMON大Q", 0.50), ("QZOXStar", 0.56)]
    frames = [W, {"wait": False, "left": L, "right": R}, {"wait": False, "left": L, "right": R}] + [{"left": L, "right": R}] * 3
    ev = Script(monkeypatch, frames).run(d.MatchTracker("QZOXStar"))
    sides = [e for _, e in ev if e[0] == "sides"][0]
    assert sides[3] == "right"
    assert [r[0] for r in sides[1]] == ["隊友丙", "BOreMON大Q"]
    assert [r[0] for r in sides[2]] == ["敵方甲", "BlDNdnipe", "KuMeTo日向"]
