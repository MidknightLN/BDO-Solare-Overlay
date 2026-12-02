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
    # 判斷原因（懸浮面板細節）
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
    # 提醒標題（懸浮面板最上面）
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
    "compat": ("相性 {v}", "Compat {v}"),
    "not_found_edit": ("查無此人(可改名)", "Not found (edit name)"),
    "not_found": ("查無紀錄", "No record"),
    "failed": ("查詢失敗", "Query failed"),
    "marked": ("雷", "Marked"),
    "opp_high": ("⚠ 比你高 {d}", "⚠ {d} above you"),
    "opp_low": ("比你低 {d}，可優先針對", "{d} below you, focus target"),
    "protect": ("注意保護", "Protect"),
    "protect_self": ("注意自保", "Stay safe"),
    # 懸浮面板元件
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
    "tray_toggle": ("顯示／隱藏懸浮面板", "Show / hide floating panel"),
    "tray_clear": ("清除畫布（血條旁資訊）", "Clear canvas (HP-bar info)"),
    "tray_quit": ("結束", "Quit"),
    "tray_match_end": ("索拉雷 Overlay：本場結束", "Solare Overlay: match ended"),
    "tray_no_key": ("找不到 API key：請在主視窗「設定」頁填入，否則無法查詢隊友與對手資料",
                    "No API key: enter it on the main window's Settings page, or teammates and opponents cannot be looked up"),
    "sum_requests": ("本場查詢 Down Attack {n} 次", "Down Attack queries this match: {n}"),
    "sum_throttled": ("（其中 {n} 次被限速重試）", " ({n} retried after rate limiting)"),
    "sum_minute": ("本分鐘剩 {n}", "{n} left this minute"),
    "sum_daily": ("今日剩 {n}", "{n} left today"),
    "sum_unit": (" 次", ""),
    "sep": ("｜", " | "),
}


# 主視窗（solare/mainwin.py）
MSG.update({
    "mw_title": ("索拉雷 Overlay", "Solare Overlay"),
    "mw_nav_home": ("首頁", "Home"),
    "mw_nav_settings": ("設定", "Settings"),
    "mw_nav_hints": ("提示", "Reminders"),
    "mw_nav_obs": ("直播", "Streaming"),
    "mw_nav_about": ("關於", "About"),
    # 首頁
    "mw_start": ("開啟 overlay", "Start overlay"),
    "mw_stop": ("關閉 overlay", "Stop overlay"),
    "mw_stopping": ("關閉中…", "Stopping…"),
    "mw_building": ("建立個人檔案中…", "Building profile…"),
    "mw_need_nick": ("請先到「設定」填入家門名稱並儲存", "Enter your family name in Settings and save first"),
    "mw_state_stopped": ("overlay：已關閉", "Overlay: stopped"),
    "mw_state_idle": ("overlay：監看中（等待進入索拉雷）", "Overlay: watching (waiting for Solare)"),
    "mw_state_waiting": ("overlay：已進場，等待開打", "Overlay: entered, waiting for the match"),
    "mw_state_match": ("overlay：對戰中", "Overlay: in match"),
    "mw_api_left": ("API 今日剩餘：{n} 次", "API calls left today: {n}"),
    "mw_api_unknown": ("API 今日剩餘：查詢後顯示", "API calls left today: shown after the first query"),
    "mw_no_key": ("找不到 API key：請到「設定」填入", "No API key: enter it in Settings"),
    "mw_start_failed": ("無法開啟 overlay：{e}", "Cannot start overlay: {e}"),
    "mw_to_tray": ("主視窗已縮到右下角圖示，overlay 繼續執行；要結束請在圖示上按右鍵", "The window is in the tray; the overlay keeps running. Right-click the tray icon to quit"),
    # 設定
    "mw_welcome": ("第一次使用：填入伺服器、家門名稱、API key，按「測試連線」確認後按「儲存」，再到首頁開啟 overlay。",
                   "First run: fill in server, family name and API key, click Test connection, then Save and start the overlay on Home."),
    "mw_region": ("伺服器", "Server"),
    "mw_close_label": ("按右上角 X 時", "When clicking X"),
    "mw_cancel": ("取消", "Cancel"),
    "mw_close_ask": ("每次詢問", "Ask every time"),
    "mw_close_tray": ("縮到右下角（繼續執行）", "Minimize to tray (keep running)"),
    "mw_close_quit": ("結束程式", "Quit"),
    "mw_close_q": ("要縮到右下角繼續執行，還是結束程式？", "Minimize to the tray and keep running, or quit?"),
    "mw_close_remember": ("記住我的選擇（之後可在「設定」頁修改）", "Remember my choice (change it later in Settings)"),
    "mw_nick": ("家門名稱", "Family name"),
    "mw_lang": ("顯示語言", "Display language"),
    "mw_key": ("API key", "API key"),
    "mw_key_show": ("顯示", "Show"),
    "mw_key_help": ("到 Down Attack 網站的開發者頁面建立（da_live_ 開頭）。存在程式資料夾的 config.json，不會上傳；不要把 config.json 傳給別人。",
                    "Create one on the Down Attack developer page (starts with da_live_). Stored in config.json in the program folder, never uploaded; don't send config.json to anyone."),
    "mw_test": ("測試連線", "Test connection"),
    "mw_testing": ("測試中…", "Testing…"),
    "mw_save": ("儲存", "Save"),
    "mw_saved": ("已儲存", "Saved"),
    "mw_saved_lang": ("已儲存；顯示語言重開程式後生效", "Saved; the display language applies after a restart"),
    "mw_locked": ("overlay 執行中：伺服器與家門名稱要先關閉 overlay 才能修改", "Overlay running: stop it before changing server or family name"),
    "mw_nick_empty": ("請填入家門名稱", "Please enter your family name"),
    "mw_test_ok": ("✅ 連線成功：{nick}　{r} 分", "✅ Connected: {nick}  rating {r}"),
    "mw_test_ok_norating": ("✅ 連線成功：{nick}", "✅ Connected: {nick}"),
    "mw_test_badkey": ("❌ API key 無效或已撤銷，請到 Down Attack 重新建立", "❌ The API key is invalid or revoked; create a new one on Down Attack"),
    "mw_test_nonick": ("❌ 這個伺服器查不到「{nick}」：確認家門名稱與伺服器", "❌ \"{nick}\" not found on this server: check the family name and server"),
    "mw_test_err": ("❌ 連線失敗：{e}", "❌ Connection failed: {e}"),
    "mw_test_nokey": ("❌ 請先填入 API key", "❌ Enter an API key first"),
    # 提示
    "mw_hints_head": ("勾選要顯示的提示；門檻改完按「儲存」立即生效。", "Tick the reminders to show; thresholds apply as soon as you click Save."),
    "mw_hint_blacklist": ("隊友是你標記過的玩家", "A teammate is a player you marked"),
    "mw_hint_rating_gap": ("隊友分數比你低很多", "A teammate is rated far below you"),
    "mw_hint_zero_grab": ("我方 0 抓（依你自己的紀錄決定是否提醒）", "No grab skills on your team (based on your own record)"),
    "mw_hint_recent_wr": ("隊友近期勝率偏低", "Teammates' recent win rate is low"),
    "mw_hint_opp_high": ("開打後：對手比你高很多（注意保護）", "In match: an opponent is rated far above you (protect)"),
    "mw_hint_opp_low": ("開打後：對手比你低很多（可優先針對）", "In match: an opponent is rated far below you (focus)"),
    "mw_rule_rating_gap_hard": ("隊友分數落差（分）", "Teammate rating gap (points)"),
    "mw_rule_opp_gap": ("對手分數落差（分）", "Opponent rating gap (points)"),
    "mw_rule_zero_grab_remind": ("0 抓：你的勝率比平時低多少才提醒", "Zero grabs: remind when your win rate drops by at least"),
    "mw_rule_recent_low": ("隊友近期勝率低於", "Teammate recent win rate below"),
    "mw_rule_class_score": ("職業相性計入提醒（關閉時只在細節顯示參考）", "Count class compatibility in reminders (off: shown as reference only)"),
    "mw_defaults": ("恢復預設值", "Restore defaults"),
    "mw_hints_saved": ("已儲存，立即生效", "Saved, applied now"),
    # 直播
    "mw_obs_enable": ("開啟 OBS 瀏覽器來源", "Enable OBS browser source"),
    "mw_obs_port": ("連接埠", "Port"),
    "mw_obs_apply": ("套用", "Apply"),
    "mw_obs_copy": ("複製網址", "Copy URL"),
    "mw_obs_open": ("在瀏覽器預覽", "Preview in browser"),
    "mw_obs_on": ("✅ 已開啟：{url}", "✅ Running: {url}"),
    "mw_obs_off": ("目前關閉", "Off"),
    "mw_obs_copied": ("已複製", "Copied"),
    "mw_obs_steps": ("1. OBS 新增「瀏覽器」來源，網址貼上上面的網址\n2. 寬高填遊戲解析度（例如 2560×1369）\n3. 放在遊戲擷取上面，右鍵「變形 → 符合畫面」\n之後懸浮面板移動、縮成一行、血條旁資訊，直播畫面都會自動跟著。",
                     "1. In OBS add a \"Browser\" source and paste the URL above\n2. Set width/height to your game resolution (e.g. 2560×1369)\n3. Place it above the game capture, right-click \"Transform → Fit to screen\"\nThe stream then follows the floating panel and HP-bar info automatically."),
    # 關於
    "mw_version": ("版本 {v}", "Version {v}"),
    "mw_about_text": ("只讀遊戲畫面（跟截圖一樣），不讀取或修改遊戲、不幫你操作滑鼠鍵盤。\n玩家資料來自 Down Attack。",
                      "Reads the game screen only (like a screenshot); never reads or modifies the game and never sends input.\nPlayer data comes from Down Attack."),
    "mw_report": ("回報問題", "Report a problem"),
    "mw_report_help": ("回報時請附上 3 張遊戲截圖（排隊畫面、進場後的語音頻道、雙方對戰訊息）和診斷資料；不要附上 API key。",
                       "Please attach 3 game screenshots (queue screen, voice panel after entering, both teams' info) and the diagnostic file; never include your API key."),
    "mw_export": ("匯出診斷資料", "Export diagnostics"),
    "mw_exported": ("已匯出：{path}", "Exported: {path}"),
    "mw_export_failed": ("匯出失敗：{e}", "Export failed: {e}"),
    "tray_open": ("開主視窗", "Open main window"),
    # 對戰分析
    "mw_nav_analysis": ("對戰分析", "Match analysis"),
    "an_sync": ("同步我的紀錄", "Sync my matches"),
    "an_syncing": ("同步中…", "Syncing…"),
    "an_synced": ("已同步：本季 {n} 場", "Synced: {n} matches this season"),
    "an_sync_failed": ("同步失敗：{e}", "Sync failed: {e}"),
    "an_no_nick": ("請先到「設定」填入家門名稱", "Enter your family name in Settings first"),
    "an_no_data": ("還沒有紀錄：按「同步我的紀錄」", "No matches yet: click \"Sync my matches\""),
    "an_class_all": ("全部職業", "All classes"),
    "an_any": ("不限", "Any"),
    "an_min_rating": ("開打前分數 ≥", "Rating before match ≥"),
    "an_from": ("從", "From"),
    "an_to": ("到", "To"),
    "an_overview": ("{n} 場　{w} 勝 {l} 敗　勝率 {wr}　分數 {pts}", "{n} games  {w}W {l}L  win rate {wr}  rating {pts}"),
    "an_tab_mates": ("隊友職業", "Teammate classes"),
    "an_tab_enemies": ("對手職業", "Opponent classes"),
    "an_tab_zero": ("0 抓影響", "Zero grabs"),
    "an_tab_session": ("連續遊玩", "Session length"),
    "an_col_class": ("職業", "Class"),
    "an_col_n": ("場數", "Games"),
    "an_col_wr": ("勝率", "Win rate"),
    "an_col_diff": ("勝率差", "vs usual"),
    "an_col_adj": ("調整後", "Adjusted"),
    "an_col_big": ("大數據", "Big data"),
    "an_col_conf": ("可信度", "Confidence"),
    "an_col_case": ("情況", "Case"),
    "an_conf_low": ("低", "Low"),
    "an_conf_mid": ("中", "Medium"),
    "an_conf_high": ("高", "High"),
    "an_zero": ("我方 0 抓", "No grabs on your team"),
    "an_grab": ("我方有抓", "Grabs on your team"),
    "an_session_row": ("每輪第 {a}～{b} 場", "Games {a}–{b} of a session"),
    "an_session_row_last": ("每輪第 {a} 場以後", "Game {a}+ of a session"),
    "an_big_src": ("大數據相性表：{region} 伺服器（{date} 建立，各職業排行前段玩家）。依「設定」頁選的伺服器顯示。",
                   "Big-data compatibility table: {region} server (built {date} from top-ranked players of each class). Follows the server chosen in Settings."),
    "an_big_none": ("大數據相性表：{region} 伺服器還沒有資料，相性只看你自己的紀錄。依「設定」頁選的伺服器顯示。",
                    "Big-data compatibility table: none yet for the {region} server, so compatibility uses only your own record. Follows the server chosen in Settings."),
    "an_mates_help": ("勝率差＝這個職業當你隊友時，你的勝率比平時（目前篩選範圍）高或低多少；大數據＝你所在伺服器的各職業排行前段玩家相性表（你用的職業配這個職業）；調整後＝你的場數少時往大數據收斂，場數越多越接近你自己的紀錄。",
                      "vs usual = your win rate with this class as a teammate minus your usual win rate (current filter); big data = compatibility table from top-ranked players (your class with this class); adjusted = pulled toward big data when you have few games, closer to your own record as games grow."),
    "an_enemies_help": ("勝率差＝遇到這個職業當對手時，你的勝率比平時高或低多少；大數據、調整後同「隊友職業」。",
                        "vs usual = your win rate against this class minus your usual win rate; big data and adjusted work as on Teammate classes."),
    "an_session_help": ("一輪＝兩場間隔不超過 {m} 分鐘。", "A session = matches no more than {m} minutes apart."),
    "an_tab_rules": ("規則效果", "Rule effects"),
    "an_rules_help": ("用你自己的紀錄算：每條規則成立時，你的勝率比平時（目前篩選範圍）高或低多少。調整後 ≤ {t} 算「有效」。要不要提醒由你在「提示」頁決定。",
                      "From your own record: how your win rate changes when each rule applies, vs your usual (current filter). Adjusted ≤ {t} counts as effective. Whether to be reminded is up to you on the Reminders page."),
    "an_col_rule": ("規則", "Rule"),
    "an_col_when": ("何時知道", "Known"),
    "an_col_base": ("平時", "Usual"),
    "an_col_verdict": ("對你", "For you"),
    "an_col_hint": ("目前提醒", "Reminder"),
    "an_when_pre": ("進場時", "On entry"),
    "an_when_match": ("開打後", "In match"),
    "an_v_effective": ("有效", "Effective"),
    "an_v_none": ("沒效果", "No effect"),
    "an_v_few": ("樣本不足", "Too few games"),
    "an_hint_on": ("開", "On"),
    "an_hint_off": ("關", "Off"),
    "an_r_rating_gap": ("隊友比你低 {g} 分以上", "A teammate {g}+ below you"),
    "an_r_zero_grab": ("我方 0 抓", "No grabs on your team"),
    "an_r_session6": ("連續遊玩第 6 場以後", "6th+ game of a session"),
    "an_r_two_losses": ("前兩場連敗", "Lost the previous two"),
    "an_r_enemy_more2": ("敵方抓技比我方多 2 個以上", "Opponents have 2+ more grabs"),
    "an_r_enemy_three": ("敵方 3 人都有抓", "All 3 opponents have grabs"),
    "an_first_done": ("已分析你的紀錄：哪些規則對你有效，在「對戰分析 → 規則效果」", "Your record is analyzed: see Match analysis → Rule effects for which rules work for you"),
    "an_chart_title": ("分數走勢（橫軸：第幾場）", "Rating (x: match number)"),
    "mw_building_profile": ("第一次使用：下載你這一季的對戰紀錄、建立個人檔案中（約十幾秒），完成後自動開啟 overlay…",
                            "First run: downloading your season's matches to build your profile (about 15 s); the overlay starts when done…"),
    "mw_obs_fail": ("OBS 瀏覽器來源無法開啟（連接埠可能被占用，換一個連接埠）：{e}",
                    "Cannot start the OBS browser source (the port may be in use; try another): {e}"),
})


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
