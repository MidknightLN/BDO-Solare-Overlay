"""overlay 顯示語言（config.json 的 hint_language：zh-TW 或 en）。

所有畫面上的文字集中在 MSG，程式用 t(key, ...) 取用；缺翻譯時退回繁中。
判斷原因用 Line（帶 tag 的字串）：提醒標題依 tag 產生，不靠比對文字，換語言也不受影響。
"""

LANGS = ("zh-TW", "en")
LANG = "zh-TW"

# 職業英文官方名稱（規格第 3 節）
CLASS_EN = {
    0: "Warrior", 1: "Hashashin", 2: "Sage", 3: "Wukong", 4: "Ranger", 5: "Guardian", 6: "Scholar",
    7: "Drakania", 8: "Sorceress", 9: "Nova", 10: "Corsair", 11: "Lahn", 12: "Berserker", 15: "Maegu",
    16: "Tamer", 17: "Shai", 19: "Striker", 20: "Musa", 21: "Maehwa", 23: "Mystic", 24: "Valkyrie",
    25: "Kunoichi", 26: "Ninja", 27: "Dark Knight", 28: "Wizard", 29: "Archer", 30: "Woosa",
    31: "Witch", 32: "Seraph", 33: "Dosa", 34: "Deadeye", 35: "Agent",
}
BRANCH_SHORT = {"zh-TW": {1: "覺", 2: "繼"}, "en": {1: "Awk", 2: "Succ"}}

MSG = {
    # 判斷原因（主面板細節）
    "gap": ("{nick} 分數 {r}，比你低 {d}（≥ {g}）", "{nick} rating {r}, {d} below you (≥ {g})"),
    "my_rating_unknown": ("你的分數未知：分差規則未檢查", "Your rating is unknown: rating-gap rule not checked"),
    "mate_rating_unknown": ("{nick} 分數未知：分差規則未檢查", "{nick}'s rating is unknown: rating-gap rule not checked"),
    "class_unknown": ("隊友職業未知：0 抓規則未檢查", "Teammate class unknown: zero-grab rule not checked"),
    "zero_remind": ("我方 0 抓（提醒：你 0 抓時勝率比平時 {z}）", "Zero grabs on your team (your win rate with zero grabs vs usual: {z})"),
    "zero_quiet": ("我方 0 抓（你 0 抓時勝率比平時 {z}，不提醒）", "Zero grabs on your team (your zero-grab effect {z}, no reminder)"),
    "class_ref": ("{nick} {cls} 相性 {v}（參考）", "{nick} {cls} compatibility {v} (reference)"),
    "class_pts": ("{nick} {cls} 相性 {v} → {pts}", "{nick} {cls} compatibility {v} → {pts}"),
    "recent_low": ("{nick} 近 {n} 場勝率 {wr} → -1", "{nick} win rate over last {n}: {wr} → -1"),
    "total": ("總分 {s}", "Total {s}"),
    "total_class": ("總分 {s}（≤ {t}：相性不佳）", "Total {s} (≤ {t}: poor compatibility)"),
    "total_recent": ("總分 {s}（≤ {t}：近期勝率偏低）", "Total {s} (≤ {t}: low recent win rate)"),
    "blacklist": ("你標記過的玩家：{names}（黑名單）", "Players you marked: {names} (blacklist)"),
    "both_unknown": ("兩位隊友都查不到資料", "No data for either teammate"),
    "wait_second": ("等待另一位隊友出現…", "Waiting for the other teammate…"),
    "query_failed": ("⚠ 查詢失敗：{e}", "⚠ Query failed: {e}"),
    # 提醒標題（主面板最上面）
    "h_blacklist": ("你標記過的玩家：{names}", "Player you marked: {names}"),
    "h_gap": ("當前隊友分數落差較大，需小心", "Large rating gap with a teammate, be careful"),
    "h_zero": ("當前隊友組合 0 抓技，較為弱勢", "No grab skills on your team, at a disadvantage"),
    "h_class": ("當前隊友相性不佳，需小心", "Poor teammate compatibility, be careful"),
    "h_recent": ("當前隊友近期勝率偏低，需小心", "Teammates' recent win rate is low, be careful"),
    "h_generic": ("當前隊友組合需小心", "Be careful with this lineup"),
    "ok": ("目前沒有需要特別注意的地方", "Nothing to watch out for"),
    "nodata": ("資料不足，自行判斷", "Not enough data, your call"),
    "provisional": ("（暫定）", "(provisional) "),
    "entering": ("進場：讀取隊友中…", "Entered: reading teammates…"),
    # 自己的資訊
    "me": ("我", "Me"),
    "me_rating": ("{r} 分", "{r}"),
    "me_recent": ("近 {n} 場 {p}（{w} 勝 {l} 敗）", "Last {n}: {p} ({w}W {l}L)"),
    "me_today": ("今日 {n} 戰 {w} 勝 {pts}", "Today {n} games, {w}W {pts}"),
    "me_today_none": ("今日尚未出戰", "No games today"),
    "me_win_streak": ("目前 {n} 連勝", "{n}-game win streak"),
    "me_lose_streak": ("目前 {n} 連敗", "{n}-game losing streak"),
    # 隊友列、血條旁
    "rating_unknown": ("分數?", "Rating?"),
    "class_q": ("職業?", "Class?"),
    "grab_q": ("抓?", "Grab?"),
    "grab_none": ("無抓", "No grab"),
    "grab_n": ("抓×{n}", "Grab×{n}"),
    "rating_pts": ("{r}分", "{r}"),
    "usage": ("常用{p}", "Usage {p}"),
    "class_wr": ("該職 {p}({n}場)", "On class {p}({n})"),
    "class_wr_short": ("該職{p}({n})", "On class {p}({n})"),
    "recent_wr": ("近{n}場 {p}", "Last {n} {p}"),
    "not_found_edit": ("查無此人(可改名)", "Not found (edit name)"),
    "not_found": ("查無紀錄", "No record"),
    "failed": ("查詢失敗", "Query failed"),
    "marked": ("雷", "Marked"),
    "opp_high": ("⚠ 比你高 {d}", "⚠ {d} above you"),
    "opp_low": ("比你低 {d}，可優先針對", "{d} below you, focus target"),
    "protect": ("注意保護", "Protect"),
    # 主面板元件
    "name_placeholder": ("輸入名字按 Enter", "Type name, press Enter"),
    "mark": ("標記", "Mark"),
    "unmark": ("取消標記", "Unmark"),
    "source": ("資料來源：Down Attack", "Data source: Down Attack"),
    "class_unknown_item": ("職業未知", "Unknown class"),
    "awakening": ("覺醒", "Awakening"),
    "succession": ("繼承", "Succession"),
    "no_name_to_mark": ("這一列還沒有名字，無法標記", "No name in this row to mark"),
    "unmarked": ("已從黑名單移除：{nick}", "Removed from blacklist: {nick}"),
    "marked_msg": ("已加入黑名單：{nick}", "Added to blacklist: {nick}"),
    "done": ("完成", "Done"),
    "updated": ("已更新 {nick}", "Updated {nick}"),
    "not_found_nick": ("查無此人：{nick}", "Not found: {nick}"),
    "requery": ("重新查詢 {nick}…", "Looking up {nick}…"),
    "expand": ("展開 ▾", "Expand ▾"),
    "collapse": ("收合 ▴", "Collapse ▴"),
    "mini_enemies": ("對手 {n} 位", "{n} opponents"),
    "mini_unverified": ("⚠ {n} 位查不到，展開可修改", "⚠ {n} not found, expand to fix"),
    "enemies_header": ("對手（名字讀錯可直接修改，按 Enter 重查）", "Opponents (fix a misread name, press Enter)"),
    # 狀態列
    "profile_refreshed": ("相性已依最新場次更新", "Profile updated with the latest match"),
    "detect_error": ("偵測錯誤：{e}", "Detection error: {e}"),
    "reading_names": ("讀取隊友名字中…", "Reading teammate names…"),
    "panel_missing": ("找不到語音面板（索拉雷競技場），可手動輸入隊友名字",
                      "Voice panel not found; you can type teammate names manually"),
    "query_failed_status": ("查詢失敗：{e}", "Query failed: {e}"),
    "query_nick_failed": ("查詢 {nick} 失敗：{e}", "Lookup of {nick} failed: {e}"),
    # 右下角圖示
    "tray_tip": ("索拉雷 Overlay（監看中）", "Solare Overlay (watching)"),
    "tray_toggle": ("顯示／隱藏", "Show / Hide"),
    "tray_clear": ("清除畫布（血條旁資訊）", "Clear canvas (HP-bar info)"),
    "tray_quit": ("結束", "Quit"),
    "tray_match_end": ("索拉雷 Overlay：本場結束", "Solare Overlay: match ended"),
    "tray_no_key": ("找不到 API key（DA_API_KEY），將無法查詢隊友與對手資料",
                    "API key (DA_API_KEY) not found; teammates and opponents cannot be looked up"),
    "sum_requests": ("本場查詢 Down Attack {n} 次", "Down Attack queries this match: {n}"),
    "sum_throttled": ("（其中 {n} 次被限速重試）", " ({n} retried after rate limiting)"),
    "sum_minute": ("本分鐘剩 {n}", "{n} left this minute"),
    "sum_daily": ("今日剩 {n}", "{n} left today"),
    "sum_unit": (" 次", ""),
    "sep": ("｜", " | "),
}


def set_lang(lang):
    global LANG
    LANG = lang if lang in LANGS else "zh-TW"
    return LANG


def t(key, **kw):
    zh, en = MSG[key]
    text = en if LANG == "en" and en else zh
    return text.format(**kw) if kw else text


def class_name(code):
    from solare import advisor as A
    if LANG == "en":
        return CLASS_EN.get(code, f"#{code}")
    return A.CLASS_NAMES.get(code, f"代碼{code}")


class Line(str):
    """判斷原因的一行文字，帶 tag（提醒標題依 tag 產生）與附加資料。存成 JSON 時就是一般字串。"""

    def __new__(klass, key, tag=None, data=None, **kw):
        s = super().__new__(klass, t(key, **kw))
        s.tag, s.data = tag, data
        return s
