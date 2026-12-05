"""MatchTracker 狀態機：用腳本化的偵測結果模擬各種情境（不需要真的截圖或 OCR）。"""
import pytest

from solare import detector as d


class Script:
    """每個 tick 的偵測結果：bars / waiting / 面板名字 / 隊伍欄。"""

    def __init__(self, monkeypatch, frames):
        self.frames, self.i = frames, 0
        monkeypatch.setattr(d, "find_bars", lambda img: (112, 156) if self.cur.get("bars", True) else None)
        monkeypatch.setattr(d, "is_waiting", lambda img: self.cur.get("wait", False))
        monkeypatch.setattr(d, "find_names_region_scale", lambda img, lay=None, *a: ((0.7, 0.1, 0.8, 0.2), lay.s)
                            if self.cur.get("panel", True) else None)
        monkeypatch.setattr(d, "read_names_pos", lambda img, me: [(n, 0.5, 0.1) for n in self.cur.get("names", [])])
        monkeypatch.setattr(d, "read_side", lambda img, region, *a, **k: self.cur.get(
            "left" if region[0] == 0.0 else "right", []))
        self.rating_reads = 0

        def fake_rating(grab, *a):
            self.rating_reads += 1
            return self.cur.get("my_rating")
        monkeypatch.setattr(d, "read_my_rating", fake_rating)
        monkeypatch.setattr(d, "read_server", lambda img, *a: self.cur.get("server"))

    def run(self, tracker):
        events = []
        tracker.clock = lambda: self.i          # 每個 tick 當作 1 秒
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
    # 使用者回報（2026-12-01 00:52）：關掉語音頻道時等待文字讀不到，被誤判開打、懸浮面板被收起。
    # 隊伍欄沒出現就不算開打，繼續等待（懸浮面板留著）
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
    monkeypatch.setattr(d, "read_names_pos", lambda img, me: calls.append(1) or [("A1", 0.3, 0.1), ("B2", 0.6, 0.1)])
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
    assert sides[4] is not None          # 自己那一列的位置（畫自己的資訊用）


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


def test_empty_row_retried_at_other_scales(monkeypatch):
    # 實測：「72 晴雨天」放大 2 倍整行讀不到，1 倍、3 倍讀得到（漏一個字）
    def fake(img, region, scales=(2,), white=True):
        rows = [("感覺睏睏的", .450), ("可惜啊", .506)]
        return rows + [("雨天", .562)] if 3 in scales else rows
    monkeypatch.setattr(d, "read_side", fake)
    v = d.SideVote()
    rows = d.MatchTracker._retry_empty(v, None, (0, 0, 1, 1), fake(None, None))
    assert rows[-1] == ("雨天", .562) and len(rows) == 3
    v.add(rows)
    assert v.empty_slots() == []
    assert d.MatchTracker._retry_empty(v, None, (0, 0, 1, 1), [("可惜啊", .506)]) == [("可惜啊", .506)]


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


def test_fast_ticks_do_not_fake_leave(monkeypatch):
    # 等待中每 0.4 秒看一次：紅藍條消失 8 次（3.2 秒）不能就算離場，要連續消失 8 秒
    t = d.MatchTracker("me")
    s = Script(monkeypatch, [{"wait": True}] + [{"bars": False}] * 10 + [{"wait": True}])
    now = [0.0]
    t.clock = lambda: now[0]
    events = []
    for s.i, s.cur in enumerate(s.frames):
        now[0] = s.i * 0.4
        events += [e[0] for e in t.tick(lambda region: None)]
    assert "left" not in events and t.state == d.WAITING


def test_server_change_means_left(monkeypatch):
    # 進場時右上角是競技場伺服器；回到原本的伺服器（連續 2 次）→ 離場，不用等紅藍條 8 秒
    arena = {"wait": True, "server": "馬羅尼-2"}
    home = {"bars": False, "server": "巴雷諾斯-3"}
    t = d.MatchTracker("me")
    s = Script(monkeypatch, [arena, arena, {**home}, {**home}, {**home}])
    t.clock = lambda: s.i * 2.0                    # 每個 tick 2 秒（剛好每次都讀伺服器）
    ev = []
    for s.i, s.cur in enumerate(s.frames):
        ev += [e[0] for e in t.tick(lambda region: None)]
    assert ev.count("left") == 1 and ev.index("left") <= 4


def test_bars_missing_with_same_server_is_not_left(monkeypatch):
    # 紅藍條消失 20 秒，但右上角還是競技場伺服器（OCR 錯一個字也一樣）→ 不算離場
    arena = {"wait": True, "server": "馬羅尼-2"}
    gone = {"bars": False, "server": "馬羅戹-2"}
    t = d.MatchTracker("me")
    s = Script(monkeypatch, [arena] + [gone] * 10)
    t.clock = lambda: s.i * 2.0
    ev = []
    for s.i, s.cur in enumerate(s.frames):
        ev += [e[0] for e in t.tick(lambda region: None)]
    assert "left" not in ev


def test_same_server_tolerates_ocr_drops():
    assert d.same_server("馬.它一2", "馬它一2") and d.same_server("馬羅尼一2", "馬它一2")
    assert d.same_server("馬一2", "馬.它一2")
    assert not d.same_server("馬羅尼一2", "巴雷諾斯一3")
    assert not d.same_server("馬羅尼一2", "馬羅尼一1")      # 同名不同分流也算換了


def test_waiting_without_text_when_no_side_panels(monkeypatch):
    # 其他語言讀不到等待文字：有比分條、左右都沒有隊伍欄 → 視為等待入場，照樣讀語音面板
    t = d.MatchTracker("me")
    s = Script(monkeypatch, [{"wait": False, "names": ["甲乙丙"]}] * 3)
    ev = kinds(s.run(t))
    assert "waiting" in ev and "teammates" in ev and t.state == d.WAITING


def test_one_side_only_is_not_match(monkeypatch):
    # 左邊疊到聊天視窗被讀成一列、右邊沒有 → 不算已開打
    t = d.MatchTracker("me")
    s = Script(monkeypatch, [{"wait": False, "left": [("(20:39)", 0.5)]}] * 4)
    assert "started" not in kinds(s.run(t)) and t.state == d.WAITING


def test_header_from_my_name():
    from solare import layout as L
    lay = L.Layout(2560, 1369, 1.0)
    hx, hy = lay.header_from_me(1877 / 2560, 181 / 1369)          # 實測：名字在標題左下角右 50、下 47 像素
    assert abs(hx * 2560 - 1826) <= 4 and abs(hy * 1369 - 134) <= 4


def test_bar_colors_without_voice_panel_is_not_waiting(monkeypatch):
    # 場外的畫面剛好有紅藍顏色（被當成比分條）、沒有等待文字也沒有語音面板 → 不算進場
    t = d.MatchTracker("me")
    s = Script(monkeypatch, [{"wait": False, "panel": False}] * 6)
    assert "waiting" not in kinds(s.run(t)) and t.state == d.IDLE


def test_bar_colors_on_outside_server_is_not_waiting(monkeypatch):
    # 場外記下的伺服器（巴雷諾斯-3），之後紅藍顏色誤判時右上角還是它 → 不算進場（就算語音面板誤判也一樣）
    t = d.MatchTracker("me")
    out = {"bars": False, "server": "巴雷諾斯一3"}
    fake = {"wait": False, "server": "巴雷諾斯一3"}
    s = Script(monkeypatch, [out] * 2 + [fake] * 5)
    assert "waiting" not in kinds(s.run(t)) and t.state == d.IDLE


def test_arena_server_differs_from_outside_enters_waiting(monkeypatch):
    # 真的進場：右上角換成競技場的伺服器（馬羅尼-2）→ 照常判定等待入場
    t = d.MatchTracker("me")
    s = Script(monkeypatch, [{"bars": False, "server": "巴雷諾斯一3"}] * 2
               + [{"wait": False, "server": "馬羅尼一2", "names": ["甲乙丙"]}] * 3)
    assert "waiting" in kinds(s.run(t))


def test_is_arena_server_ignores_number_and_ocr_drops():
    for s in ("馬羅尼一2", "馬羅尼-5", "馬一2", "馬它一2", "馬羅戹一2", "馬尼一1"):
        assert d.is_arena_server(s), s
    for s in ("巴雷諾斯一3", "巴一3", "梅迪亞-1", "卡爾佩恩一2"):
        assert not d.is_arena_server(s), s


def test_other_outside_server_is_not_waiting_even_unseen(monkeypatch):
    # 場外伺服器沒記過（直接開程式）、紅藍顏色誤判：右上角不是馬羅尼 → 不算進場
    t = d.MatchTracker("me")
    s = Script(monkeypatch, [{"wait": False, "server": "梅迪亞一1"}] * 5)
    assert "waiting" not in kinds(s.run(t)) and t.state == d.IDLE


def test_prune_debug_keeps_recent_days(tmp_path):
    """cache/debug 只留最近 7 天：舊截圖刪掉，ocr.txt／events.txt 舊的行刪掉。"""
    import time
    from solare import detector as D
    now = time.mktime((2026, 12, 10, 12, 0, 0, 0, 0, -1))
    for n in ("20261201_100000_left.png", "20261203_100000_left.png", "20261209_100000_vstrip.png"):
        (tmp_path / n).write_bytes(b"x")
    (tmp_path / "ocr.txt").write_text("20261201_100000_left\t[]\n20261209_100000_vstrip\t{}\n", encoding="utf-8")
    (tmp_path / "events.txt").write_text("2026-12-02 10:00:00\tidle\ta\n2026-12-03 00:00:01\tidle\tb\n", encoding="utf-8")
    D.prune_debug(str(tmp_path), now=now)
    assert sorted(p.name for p in tmp_path.glob("*.png")) == ["20261203_100000_left.png", "20261209_100000_vstrip.png"]
    assert (tmp_path / "ocr.txt").read_text(encoding="utf-8") == "20261209_100000_vstrip\t{}\n"
    assert (tmp_path / "events.txt").read_text(encoding="utf-8") == "2026-12-03 00:00:01\tidle\tb\n"
    D.prune_debug(str(tmp_path / "none"))                       # 資料夾不存在也不出錯


def test_panel_scale_from_header_and_me():
    """語音面板：標題和自己名字的上下距離 → 縮放比例；跟比分條差很多時用面板的。"""
    from solare import layout as L
    lines = [("索拉雷競技場", (100, 50, 280, 66)), ("TestUser", (151, 105, 230, 121))]   # 名字中心比標題底低 47px → s=1
    orig = d.ocr_lines
    d.ocr_lines = lambda img: lines
    try:
        img = __import__("numpy").zeros((1369, 2560, 3), "uint8")
        region, s = d.find_names_region_scale(img, L.Layout(2560, 1369, 1.83), "TestUser")
        assert s == 1.0
        assert region == d.find_names_region_scale(img, L.Layout(2560, 1369, 1.0), "TestUser")[0]
        _, s = d.find_names_region_scale(img, L.Layout(2560, 1369, 1.05), "TestUser")
        assert s == 1.05                                             # 差不多：沿用比分條量的
    finally:
        d.ocr_lines = orig


def test_wrong_bar_scale_corrected_by_panel(monkeypatch):
    """場外紅藍色東西把縮放量成 1.83；進場時語音面板量到 1.0 → 改用 1.0，記一筆事件。"""
    t = d.MatchTracker("TestUser")
    t.set_screen(2560, 1369)
    t.layout = d.L.Layout(2560, 1369, 1.83)
    t._enter_waiting()
    region = t._use_region(((0.7, 0.1, 0.8, 0.2), 1.0))
    assert region == (0.7, 0.1, 0.8, 0.2) and t.layout.s == 1.0 and t._scales == [1.0]
    assert t.scale_events == ["介面縮放 1.00（語音面板）"]


def test_scale_change_while_waiting_refinds_names(monkeypatch):
    t = d.MatchTracker("TestUser")
    t._enter_waiting()
    t.names_region = (0.7, 0.1, 0.8, 0.2)
    for _ in range(3):
        t._update_scale(112 * 0.8)
    assert abs(t.layout.s - 0.8) < 0.01 and t.names_region is None
