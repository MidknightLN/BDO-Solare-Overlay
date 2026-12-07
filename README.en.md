# BDO Solare Overlay

[繁體中文](README.md) | **English**

An overlay for the Black Desert Online **Solare Arena** 3v3 that helps you decide whether a match is worth playing. **Data source: Down Attack** (Public Solare API).

- **While waiting to enter**: automatically reads your teammates' names from the voice-chat panel → queries Down Attack → shows **reminders** with reasons (e.g. "當前隊友組合 0 抓技，較為弱勢": your team has no grab skills)
- **After the match starts**: next to each player's HP bar in the left/right team panels, shows their rating, class, grab-skill count, and recent win rate on that class
- **Blacklist**: when a player you marked is your teammate again, that reminder is listed first
- **After every match**: recalculates your "teammate class compatibility" from your latest results, and notifies you how many API queries the match used
- **Analysis tools**: your class compatibility, how many matches you left, how matches with reminders actually turned out, and whether a specific teammate is really bad
- Reads the game screen only (screen copy + Windows OCR). **No key input, no game memory access, no administrator rights needed**

> The overlay's UI is in Traditional Chinese (the game client it targets is the Taiwan server). UI labels below are quoted in Chinese with English translations.

---

## Contents

1. [Disclaimer](#disclaimer)
2. [Requirements](#requirements)
3. [How It Works](#how-it-works)
4. [Installation / Usage](#installation--usage)
5. [Project Structure](#project-structure)
6. [Notes](#notes)

---

## Disclaimer

> **This project is for personal learning and research purposes only.**
>
> - This tool reads the game screen (screen copy + OCR) and displays assistive information. **It may violate the Black Desert Online terms of service.** Use at your own risk
> - The author accepts no responsibility for any loss (including but not limited to account penalties) or legal liability arising from its use
> - This project is **not affiliated** with Pearl Abyss, Black Desert Online, or Down Attack
> - Player data comes from the Down Attack public API and must be credited when displayed; follow its terms of use and query limits

---

## Requirements

- Windows 10 version 2004 or later (needed to exclude the overlay from screen capture)
- The **Traditional Chinese OCR language pack** installed in Windows (usually built in if the system language is Traditional Chinese)
- Python 3.9 or later
- **Servers**: API queries support TW, NA, EU, KR, JP, SA, ASIA, RU, TR, but **screen detection currently only supports the Traditional Chinese game client** (other client languages are not calibrated yet; see "Notes")

**Game settings**

- Display mode: **Windowed** or **Borderless windowed** (the overlay cannot draw over exclusive fullscreen)
- Resolution and the in-game UI size (50%–200%) are **calibrated automatically**, with no setup (tested: 2560×1440 maximized window; 1920×1080 at UI 100% / 80% / 70%)
- **The game must be in the foreground** during detection (detection pauses and the HP-bar info hides when you switch to another window; both come back when you switch back)

---

## How It Works

Detection runs only while **the game is in the foreground** (it pauses when you switch away):

| Stage | How it is detected | Frequency / cost |
|---|---|---|
| Idle (outside a match) | Only checks the **red/blue score bar** at the top of the screen (pure pixels, ~1 ms); reads your own rating while the Solare panel is open; notes the top-right server (outside the arena it's a different server) | Once per second; the panel every 3 s, the server every 10 s (~5 ms, ~40 ms) |
| Waiting to enter | "**正在等待其他參加者入場**" (waiting for other participants) appears at top center; if that text can't be read (other languages, covered), **the score bar is visible but neither team panel has appeared**, the top-right server is the arena server ("馬羅尼" on the Traditional Chinese client, any number; for other languages set `keywords.arena_server` in `config.json`, otherwise it's compared with the server noted outside), and the voice panel is visible, it also counts → the floating panel pops up | — |
| Reading teammates | Finds the "索拉雷競技場" (Solare Arena) header of the voice panel at the top right (or, if not found, **your own family name**, which is always first in the voice panel) and reads the names below it (two passes: original image and white-text-only) | **Every 0.4 s** while waiting and before both teammates are found; back to once per second afterwards |
| Match start | The waiting text disappears **and both side team panels appear** (merely failing to read the waiting text does not count as a start) | Reads the team panels about 3 times, then stops |
| Leaving | **The server name at the top right changes** from the arena server recorded on entry (e.g. normally "巴雷諾斯-3", in the arena "馬羅尼-2") on 2 consecutive reads, or **the game window is closed** (closing the game is how you leave). If the server can't be read, the score bar is used instead: missing for 8 consecutive seconds (30 seconds when the server is readable) | Top right read every 2 s while waiting / in a match (~40 ms) |

- A teammate is queried **as soon as their name first appears**; if they leave the voice channel later, the name already read is kept
- After the match starts, your teammates reuse the data from the waiting phase; only the 3 enemies are queried
- Screen reading only: no key input, no game memory access
- The overlay itself is excluded from screen capture, so it never blocks detection
- **Automatic calibration**: the game UI is sized in pixels regardless of resolution, and each element is anchored to a fixed spot (score bar at top center, team panels at the left/right edges centered vertically, server at the top right). The program measures the UI scale from the score bar's distance to the top of the screen (112 px at 100%) and derives every other region, plus the HP-bar info position and font size, from it; changes of resolution or UI size are picked up automatically

---

## Installation / Usage

### 0. Players: download the exe (no Python needed)

1. Download `SolareOverlay-<version>.zip` from the GitHub **Releases** page and unzip it anywhere
2. Double-click **SolareOverlay.exe** (if Windows shows "Windows protected your PC", click "More info" → "Run anyway")
3. It opens on Settings the first time: fill in server, family name and API key (see 1-2), click "Test connection" → "Save", then click "Start overlay" on Home
   - The first start downloads your season's matches to build your profile (about 15 seconds) and opens Match analysis → Rule effects

- The settings file `config.json` and the records in `cache\` are created next to the exe; to update, copy the new folder over the old one and your settings and records are kept
- Program messages and errors go to `cache\debug\app.log`
- "1. Installation" below is for running from source (developers)

**Packaging (developers, for a new release)**: first run `.venv\Scripts\python.exe -m pip install pyinstaller` once, then `.venv\Scripts\python.exe -m tools.build_exe` → `dist\SolareOverlay-<version>.zip`.
It runs the exe's self-check automatically (`SolareOverlay.exe --selftest`, results in `selftest.txt`) and only creates the zip if it passes; the package contains no personal data.
For your own daily use just run from source (desktop shortcut); code changes don't need repackaging.

### 1. Installation

#### 1-1 Create a venv and install packages

```
cd /d <project folder>
py -3.9 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

> If pip reports `CERTIFICATE_VERIFY_FAILED` (your network uses an intermediate certificate): export the Windows root certificates to a PEM file
> and run `pip install --cert <pem file> -r requirements.txt`. Do not disable certificate verification.

#### 1-2 Set the Down Attack API key

Create a key on the Down Attack developer page (starts with `da_live_`), paste it on the main window's Settings page, click "Test connection", then "Save" (see 2-1).

- The key is stored in `config.json` in the program folder (`api_key` field); to change it, paste the new key on Settings and save
- `config.json` is never uploaded (excluded by `.gitignore`) and "Export diagnostics" leaves the key out; **don't send `config.json` to anyone**

#### 1-3 Build your profile (class compatibility)

The first time you click "Start overlay" in the main window, the program downloads your season's matches and builds your profile automatically (about 15 seconds); no command needed. Use the command below only to add reference players or a rating filter:

```
.venv\Scripts\python.exe -m solare.advisor profile YourFamilyName --games 600 --ref RefPlayerA --ref RefPlayerB
```

The first run fetches the whole season for you and each reference player (about 12 requests per player); later runs only fetch new matches. See "4. Analyze your class compatibility" for the parameters.

For servers other than TW, add `--region` (e.g. `--region NA`); once `region` is set in `config.json`, you no longer need it.

#### 1-4 Class icon fingerprints (optional)

The class icon fingerprint file `solare/icon_fingerprints.json` ships with the project; nothing to build. It is extended automatically after each match using that match's record (no API cost; if the match isn't in the API yet it retries a few minutes later, and pending icons are kept in `cache/icons/pending.json` across restarts). When you leave before the match starts, voice-panel icons are learned from the teammate data looked up on entry: only classes you picked manually, or players with 10+ recent games and at least 90% on one class. If you have your own recorded screenshots, you can add a batch first:

```
.venv\Scripts\python.exe -m tools.build_icon_fingerprints
```

- Reads full frames in `samples/` plus team-panel captures and voice-panel icon strips in `cache/debug/`, labeling each player's class from the local match cache
- Merges with your existing personal samples (duplicates kept once), so samples learned after matches or early leaves are not overwritten
- Only fingerprints are stored (edge features of the icon's central emblem, 12×12 numbers), not images

### 2. Every session

#### 2-1 Start

**Double-click the "索拉雷 Overlay" icon on your desktop.** Create the shortcut first (once; again if you move the project folder):

```
cd /d <project folder>
.venv\Scripts\python.exe -m tools.make_shortcut
```

- Starting from the icon shows no cmd window; messages and errors go to `cache/debug/app.log`
- Clicking the icon while the program is already running just brings up its main window instead of starting a second copy
- You can still start from cmd: `.venv\Scripts\python.exe app.py` (messages appear in cmd)

The **main window** opens (menu on the left):

| Page | Contents |
|---|---|
| Home | "Start overlay / Stop overlay" button, "Show / hide floating panel" and "Clear canvas (HP-bar info)" (available while the overlay runs), current state (watching / entered / in match), your rating and today's record, API calls left today |
| Settings | Server, family name, display language, when clicking X (ask / minimize to tray / quit), API key ("Test connection" looks yourself up once to check the key, server and family name) |
| Reminders | On/off switch and threshold for each reminder, applied as soon as you click Save; "Restore defaults" |
| Match analysis | **Rule effects**: from your own record, how your win rate changes when each rule applies (rating gap, zero grabs, 6th+ game of a session, lost the previous two, opponents with 2+ more grabs, three opponent grabs), marked effective / no effect / too few games; "teammate learning a class" matches the recent matches the overlay logged for each teammate on entry (`decisions.jsonl`) to the results, with a second row showing the big-data result at the same threshold (marked "Big data") for comparison; changing the threshold on the Reminders page recomputes both rows, and whether to be reminded is up to you (this tab opens automatically after your profile is first built); "Sync my matches"; filter by class, rating before the match and date; overview (with your season high and current rating); a "Rating chart" tab with your rating after each match; win-rate comparison by teammate class and opponent class (once the overlay reads this match's teammates and opponents, their class names are highlighted in yellow and the row is shown in bold until you leave; all classes listed, with classes you've never met filled in from big data; with a "Big data" column from the top-ranked players' compatibility table **for the server chosen in Settings**. Opponent classes lean on it when you have few games; the adjusted value for teammate classes uses only your own record (big-data teammate compatibility didn't predict later results in a time-split test), so the big-data column is for reference only; TW, NA, EU, KR, JP, ASIA and SA have tables so far, other servers show "none yet" and use only your own record), zero grabs and session length (game number within a session); **By rating**: average match length, your damage/min, CC/min, deaths, teammate deaths, damage taken/min, opponent rating and win rate per 100-point band of your rating before the match (per-minute numbers are the band total divided by its total minutes, so longer matches weigh more), with a sentence on top comparing your current band's damage/min with your average in all lower bands and with the previous band (e.g. "at or above your average below 1700, but 8% below the 1600 band"); bands with fewer than 5 matches are gray and not compared; **Review**: one row per match with a verdict (who was below usual), and clicking a match shows each player's damage/min, K/D and CC this match vs their own usual on the same class in the same 100-point rating band (their rating before this match), plus their usual across all bands (teammates and opponents: the last 50 matches fetched in the same call the overlay already makes, so no extra API use; you: your local record); fewer than 5 matches shows "not enough data", the band trend sentence is shown on top as well, and damage/min 20%+ below usual or 1.5+ more deaths is shown in red; matches played with the overlay running also show each player's time alive (share) and damage per alive minute, and hovering the alive column shows how long they lasted in each round, and "down order per round" lists, round by round, which player down each player was across both teams (all 6 counted; 1 = first, same second = same number; 0 = alive at the end of the round; - = HP bar already empty when the round started, e.g. disconnected) (the team-panel HP bars are measured every second during the match by counting red pixels, no OCR, about 2ms; each round counts from the first damage until one team is wiped, so the pre-round countdown is excluded; bars jumping back to full mark a new round, while slowly recovering from near-empty is not a death; closing the overlay or the game mid-match still saves the record up to that point). Computed from your local records; only syncing uses the API (usually 1 call) |
| Streaming | OBS browser source switch, port, copy URL (see 3-6) |
| About | Version, report a problem, export diagnostics |

- First run: the main window opens on Settings. Fill in server, family name and API key, click Save, then click "Start overlay" on Home
- Available servers: `TW` (default), `NA`, `EU`, `KR`, `JP`, `SA`, `ASIA`, `RU`, `TR`
- Detection starts only after you click "Start overlay"; the **orange dot** in the taskbar tray is always there
- Stop the overlay before changing server or family name; the display language applies after a restart
- **Clicking the main window's X**: follows "When clicking X" on Settings: ask every time (default, with "Remember my choice"), minimize to the orange dot (detection continues; click the dot to reopen), or quit
- The main window can be resized freely; scroll bars appear when the content doesn't fit
- You can also set the family name and server from the command line: `app.py YourFamilyName --region NA` (saved to `config.json`)

#### 2-2 Recommended order

1. After entering the game, **open the Solare panel once** (keep it open for 3+ seconds) → the program reads your current rating (used by the rating-gap rule)
2. Queue up → the floating panel pops up while waiting to enter; a verdict appears about 1–2 seconds after a teammate joins the voice channel
3. Decide for yourself based on the reminders:
   - **Play**: after the match starts, info for both teams appears next to the HP bars, and after 5 seconds the floating panel **collapses to one line** (number of opponents and how many weren't found); click "展開 ▾" (Expand) to restore it. It hides after you leave the arena
   - **Leave**: just **close the game**; the program records the match as "left"
4. About 8 seconds after the match ends and you leave the arena, the HP-bar info disappears and a tray notification shows the query count; your compatibility is then recalculated automatically

#### 2-3 Quit

- Right-click the orange dot → "Quit"
- Or press **Ctrl+C** in cmd, or type **q** and press Enter

#### 2-4 Orange-dot right-click menu

| Item | Action |
|---|---|
| Open main window | Open the main window (clicking the dot also works) |
| Show / hide floating panel | Manually open or hide the floating panel (also on the main window's Home page) |
| Clear canvas (HP-bar info) | Manually clear the HP-bar info if it did not disappear by itself (also on the main window's Home page) |
| 結束 (Quit) | Exit the program |

### 3. Screens and controls

#### 3-1 Floating panel (while waiting to enter)

```
我 YourFamilyName 羽士(覺) 1550 分｜近 20 場 55%（11 勝 9 敗）｜今日 12 戰 6 勝 +24｜目前 3 連敗
⚠ 你標記過的玩家：PlayerA
⚠ 當前隊友組合 0 抓技，較為弱勢
你標記過的玩家：PlayerA（黑名單）
我方 0 抓（提醒：你 0 抓時勝率比平時 -17%）
[PlayerA     ] [蘭  ▼] [覺醒 ▼]  抓×1  1500分  常用100%  該職 45%(20場)  近20場 45%  [取消標記]
[PlayerB     ] [遊俠 ▼] [覺醒 ▼]  抓×1  1520分  常用90%   該職 60%(18場)  近20場 65%  [  標記  ]
已加入黑名單：PlayerA                                            資料來源：Down Attack
```

- **The top line is your own info**: rating, last-20 win rate, today's record (counted from 5 a.m. server time of the server chosen in Settings, so late-night games count as the same day; match-analysis dates work the same way), and current win/losing streak; computed from the local match cache with no API cost
- **Reminders** (orange ⚠), one line per triggered rule:
  - "你標記過的玩家：name" (a player you marked; blacklist)
  - "當前隊友分數落差較大，需小心" (large rating gap with a teammate, be careful)
  - "當前隊友組合 0 抓技，較為弱勢" (your team has no grab skills, at a disadvantage)
  - "當前隊友可能在練角，需小心" (a teammate may be learning a new class, be careful)
  - "當前隊友近期勝率偏低，需小心" (teammates' recent win rate is low, be careful; scored rule, off by default)
  - "當前隊友相性不佳，需小心" (poor teammate compatibility; only when class scoring is on and most points came from it)
- With no reminders it shows green "目前沒有需要特別注意的地方" (nothing to watch out for); gray "資料不足，自行判斷" (not enough data, your call) when data is missing
- The **reasons** are listed below (which rule fired, points added or subtracted)
- With only one teammate known, the verdict is marked "（暫定）" (provisional) and updates when the second joins the voice channel
- Query failures are shown in red with the reason
- One row per teammate: name, class, awakening/succession, grab count, rating, how often they play that class, recent win rate on that class, win rate over the last 20 matches, **compatibility** (your win-rate difference with this class as a teammate, from your own record only; "none" if you've never teamed with it)
- The floating panel can be dragged; its position is remembered
- The slider next to "收合 ▴" (Collapse) sets opacity (30–100%) for the panel and the HP-bar info; it's remembered
- Closing the in-game voice panel does **not** close the floating panel (the match only counts as started once the team panels appear)

> Leaving before the opponents' info (the team panels at match start) appears **costs no rating**; once it appears you can no longer leave.

#### 3-2 Manual corrections

| Situation | What to do |
|---|---|
| Name misread / not read | Click the name box, type the correct name, **press Enter** to query (works even before OCR has read anyone) |
| Wrong class | **Choose the class first, then awakening/succession**; the verdict is recalculated immediately. For single-form classes (悟空、智者、女大劍、神槍、探員、莎亦, as named in the class menu) the second menu is disabled |
| Opponent name misread / not read (after the start) | Click "展開 ▾" (Expand) on the one-line panel, edit the name in the opponents section and **press Enter** to re-query (an opponent whose name couldn't be read still gets an empty name box, marked "Name unreadable"); the HP-bar info updates too. "收合 ▴" (Collapse) at the top right of the full panel shrinks it again |
| Opponent class wrong (after the start) | In the same opponents section, pick the class and awakening/succession; the grab count and class win rate next to the HP bar update (no API cost) |

- **Only Enter triggers a query**; leaving the box does not submit (prevents WASD movement keys from being typed in and treated as a name)
- After Enter, **keyboard focus returns to the game automatically**
- Corrected names are **remembered permanently**: if OCR reads the original misspelling again, it is replaced with your correction
- **Players you've met are remembered**: teammates and opponents from your match history, plus anyone looked up. If a name read by OCR looks like someone you've met (one or two leading characters missing, or one character wrong), that player is queried first. This compensates for characters Windows OCR can't recognize (e.g. "泠")
- **Misread names are learned after each match**: the names read on entry are compared with that match's record (e.g. "月星可" was really "泠月星河"), so next time the right player is queried directly; no API cost
- A manually chosen class is kept even after the second teammate appears and the list refreshes

#### 3-3 Blacklist

- The "**標記**" (mark) button at the right end of each teammate row: click to add them to the blacklist (it turns into a red "**取消標記**" (unmark)); click again to remove
- Marking later: in the main window, Match analysis → Review, click a match, then right-click a player row below and choose "Add to blacklist / Remove from blacklist" (teammates and opponents both work); blacklisted names are prefixed with "[blacklisted]" ("［黑名單］" in Chinese), and the floating panel is re-evaluated right away if the overlay is running
- A blacklisted teammate → the reminder "**你標記過的玩家：name**" (a player you marked), listed before all other reminders
- After the match starts, blacklisted players (including enemies) get a red "**雷**" mark next to their HP bar
- The list is stored in the `blacklist` field of `config.json` and can be edited directly
- Matching is case-insensitive; names of 3+ characters tolerate one OCR error (2-character names must match exactly to avoid false hits)
- Not sure whether someone is really bad? Check their record first with "6. Analyze a teammate"

#### 3-4 HP-bar info (after the match starts)

```
[75 PlayerC    ▬▬]▌1590  諾娃(繼)  抓×1  該職55%(20)
[68 PlayerA    ▬▬]▌雷 1500  蘭(覺)  抓×1  該職45%(20)  注意保護
                     EnemyD ▌1750  忍者(覺)  抓×2  該職60%(20)  ⚠ 比你高 200
                     EnemyE ▌1380  魔女(覺)  無抓  該職40%(15)  比你低 170，可優先針對
```

- A transparent canvas like Epic Pen: **click-through and not draggable**; a semi-transparent strip sits right next to each player's HP bar
- Content: **rating, class (usage share), grab count (green = has grabs, red = none), recent win rate on that class (match count)**
- **The class comes from the class icon next to the name** (the voice panel while waiting, the team panels after the start); awakening/succession is whichever branch they played more on that class in their last 20 matches. If they haven't played that class recently, the branch is left blank for you to pick
- When the icon isn't recognized, the class is their most-played class + branch over the last 20 matches; a share below 100% is shown, e.g. `守護者(繼)70%`
- After the start, teammates on your side's panel are matched to the two confirmed while waiting (including names you corrected), so a misread name isn't looked up as someone else
- Sorcerer and Witch icons look alike: the icon is used only when both templates exist and it clearly matches one of them; otherwise recent records decide
- Your team is not always on the left (it depends on red or black sun side); the program decides by which panel contains your name
- Each HP-bar row only ever shows one line of info (different spellings read for the same row count as the same person)
- Players not found show their name and "查無紀錄" (no record); blacklisted players get a red "雷"
- **Your own row** is shown too (marked with a green "我" (me)): the rating comes from the in-game panel, class and win rate from the local match cache, **with no API query**
- **Opponent hints**: an opponent 150+ points above you → "⚠ 比你高 …" (… above you), and the lowest-rated player on your team (including you) is marked: a teammate gets "注意保護" (protect), you get "注意自保" (stay safe); an opponent 150+ points below you → "比你低 …，可優先針對" (… below you, focus target). Threshold `opp_gap`; can be turned off in the settings. An opponent who may be learning a class → "練角？近期 N 場" (new class? N recent) (`opp_alt`)
- With `hint_language` set to `en`, all of these texts are shown in English
- Hidden while the game is in the background and shown again when you switch back; cleared after the match

#### 3-5 Settings (config.json)

Reminder switches and thresholds can be changed on the main window's Reminders page. `config.json` lives in the project folder and is created automatically with the default settings filled in (you can also copy the example `config.example.json` to `config.json` and edit it); a short description of each field is in `config_說明.txt` (Traditional Chinese) in the same folder and in the table below. You can adjust the fields below (all optional; omitted fields use the defaults):

```json
{
 "my_nick": "YourFamilyName",
 "region": "TW",
 "hint_language": "en",
 "rules": {"rating_gap_hard": 150, "opp_gap": 150, "zero_grab_remind": -0.05},
 "hints": {"blacklist": true, "rating_gap": true, "zero_grab": true,
           "alt_class": true, "recent_wr": false,
           "opp_high": true, "opp_low": true, "opp_alt": true},
 "blacklist": ["PlayerA"],
 "show_in_screenshot": false
}
```

| Field | Meaning |
|---|---|
| `region` | Server: TW, NA, EU, KR, JP, SA, ASIA, RU, TR |
| `hint_language` | Overlay display language: `zh-TW` or `en` (reminders, reasons, class names, HP-bar info, menus) |
| `rules` | Thresholds, e.g. `rating_gap_hard` (how far below you a teammate must be to trigger a reminder), `opp_gap` (how far above/below you an opponent must be to show a hint), `zero_grab_remind` (how low your zero-grab effect must be to remind), `alt_max` (at most how many of a teammate's last 20 matches on this class count as learning). Full list: `RULES` in `solare/advisor.py` |
| `hints` | On/off per reminder: `blacklist`, `rating_gap`, `zero_grab`, `alt_class` (teammate learning a class), `recent_wr` (recent win rate), `opp_high` (opponent much higher, including "protect" / "stay safe"), `opp_low` (opponent much lower), `opp_alt` (opponent learning a class) |
| `blacklist` | Blacklist (clicking "標記"/"Mark" on the floating panel or adding from the Review right-click menu also writes here) |
| `show_in_screenshot` | When `true`, the overlay appears in screenshots (for bug reports); keep it `false` normally |
| `obs` | OBS streaming: `enabled` (default `false`), `port` (default 8765); see "3-6 OBS streaming" |

- Invalid values (text where a number is expected, a switch that isn't true/false, unknown fields) print a `[設定] …` notice in cmd at startup and fall back to the defaults
- You can edit it while the program is running: when the program saves, it only updates the fields it changed itself (rating, panel position, blacklist) and keeps your manual edits; thresholds, switches, and language take effect after a restart

#### 3-6 OBS streaming

The overlay windows are excluded from capture (so they never block detection), which means OBS "Game Capture" can't see them. For streaming, use a **Browser source** instead: it shows the same content you see (floating panel + HP-bar info) and lines up with the game automatically.

**Setup**

1. On the main window's Streaming page, tick "Enable OBS browser source" → "Apply" (takes effect immediately), then "Copy URL"; or set `obs.enabled` to `true` in `config.json` and restart the program
2. In OBS, add a "Browser" source: URL `http://127.0.0.1:8765/`, width/height = **your game resolution** (e.g. 2560×1369)
3. Put it above the game capture and right-click "Transform → Fit to screen" (or make it the same size and position as the game capture)
4. No further adjustment needed: moving the floating panel, collapsing it, and the HP-bar info appearing or disappearing all update on stream (within ~0.5 s)

**Check the connection** (no OBS needed; open these in any browser)

| URL | You should see |
|---|---|
| `http://127.0.0.1:8765/state` | `"panel": {"version": 1 or more, "x": …, "y": …, "w": …}`: the floating panel has been sent (position as a fraction of the game screen) |
| `http://127.0.0.1:8765/panel.png` | An image of the floating panel |
| `http://127.0.0.1:8765/canvas.png` | The HP-bar info (only after a match starts) |

- `version` stays `0` and `panel.png` returns 404: the overlay hasn't found the game screen yet. Make sure the game is on screen (not minimized, loading, or hidden in the tray); it is sent automatically within ~2 s once found
- `visible: false`: the floating panel is currently hidden (not queuing or in a match), so it doesn't show on stream either; this is normal. It turns `true` when you queue for Solare and the panel appears
- Live test: queue for Solare → when the floating panel appears, it should appear in the same spot in the OBS preview → drag it and collapse it, and check the stream follows → after the match starts, check the HP-bar info appears

**Notes**

- Local only (127.0.0.1); other computers can't connect
- If the port is taken, change `obs.port` (e.g. 8766) and update the OBS URL to match
- When the game is in the background the HP-bar info hides on your screen, but it stays on stream

### 4. Analyze your class compatibility

"Class compatibility" = **how much higher or lower your win rate is than usual when a given class is your teammate**. It is computed from your own match history, because compatibility depends on the class you play.

#### 4-1 Build / update your profile

```
.venv\Scripts\python.exe -m solare.advisor profile YourFamilyName --games 600 --ref RefPlayerA --ref RefPlayerB
```

| Parameter | Meaning | Suggested |
|---|---|---|
| `--games` | Maximum number of matches to use | `600` (about one season) |
| `--min-rating` | Only use matches where your **pre-match rating ≥ this value** | Leave out (use all matches) |
| `--ref` | **Reference players**: other players of the same class as you (e.g. same-class players on the leaderboard); repeatable. Their data fills in when your own sample for a class is small | 2–3 players |
| `--current-rating` | Set your current rating manually when it cannot be fetched | Usually not needed |

Example output:

```
YourFamilyName：300 場，平時勝率 45.0%，參考玩家 ['RefPlayerA', 'RefPlayerB']
0 抓影響（調整後）：-15.0%
目前分數：1600
加分隊友： ClassA(覺) +15%、ClassB(繼) +12% …
扣分隊友： ClassC(覺) -12%、ClassD(覺) -10% …
本次查詢 3 次（限速重試 0 次），今日剩 4900 次
```

(300 matches, baseline win rate 45.0%; zero-grab effect −15.0%; current rating 1600; good / bad teammate classes; 3 queries used, 4900 left today.)

**No need to run this often**: the overlay **recalculates automatically after every match** (one query for your newest matches; reference players come from the local cache).
The API sometimes takes 20–30 minutes to list a just-finished match, so if it is not there yet the program retries after 1, 2, 5, 10, and 20 minutes.
Only rerun it manually when you want to change reference players or thresholds.

#### 4-2 Full compatibility table

```
.venv\Scripts\python.exe -m solare.advisor classes YourFamilyName
.venv\Scripts\python.exe -m solare.advisor classes YourFamilyName --all    # include classes with too few samples
```

Offline; reads the profile you already built:

```
YourFamilyName 的隊友職業相性（建立於 YYYY-MM-DD HH:MM；300 場；參考玩家 RefPlayerA, RefPlayerB）
平時勝率 45.0%　我方 0 抓影響 -15.0%
判定：自己＋參考合計 ≥ 8 場才計分；≥ +8% 加 1 分、≤ -8% 扣 1 分
隊友職業          相性    自己    參考  判定
ClassA(覺)     +15.0%      20      40  加分 +1
…
ClassB(覺)      +8.0%      25      50  —
…
ClassC(覺)     -12.0%       8      12  扣分 -1
```

#### 4-3 Reading the table

| Column | Meaning |
|---|---|
| **相性** (compatibility) | How much higher (+) or lower (−) your win rate is than your **baseline** with this class as a teammate, after shrinkage |
| **自己** (own) | Number of your matches with this class as a teammate |
| **參考** (reference) | Number of reference-player matches with this class as a teammate |
| **判定** (verdict) | Good (≥ +8%) or bad (≤ −8%) compatibility; during entry it is listed in the details for reference only and does not trigger a reminder |

- **Shrinkage**: small samples are pulled toward 0 (k = 10), so "3 wins in 3 matches" does not become +50%
  - Prior = sum of the reference players' win-rate differences ÷ (reference matches + 10)
  - Adjusted = (your win-rate difference × your matches + prior × 10) ÷ (your matches + 10)
- Classes with **own + reference < 8 matches** are not scored (only visible with `--all`, marked "樣本不足" (insufficient sample))
- The table shows rounded values; e.g. `+8.0%` may actually be +7.96%, which has not reached the +8% threshold
- Each class has only 5–40 matches, so the error is roughly ±10–15%: **treat it as a direction only**
- Compatibility is the average for **the class**, not for the person: if the class is good but the person is bad, use the blacklist
- You may already have left "obviously bad" combinations manually in the past, so the effect of bad classes may be **underestimated**

#### 4-4 "Zero-grab effect"

How much lower your win rate is than usual when your three-player team (including you) has **no class with a grab skill**. Only when it is −5% or worse does a zero-grab lineup trigger a reminder (`zero_grab_remind` in `RULES`). With few zero-grab matches the number is pulled toward 0 (k = 10), so a handful of matches won't trigger reminders. The grab table is `GRAB` in `solare/advisor.py` (number of grabs for each class's awakening/succession).

### 5. How many matches you left and how matches with reminders turned out

```
.venv\Scripts\python.exe -m tools.review_decisions YourFamilyName
```

Usually 1 request (matches are cached locally). The output has three parts:

1. **Decision log stats**: every verdict the overlay recorded — **how many matches you left and played**, grouped by "no reminder / reminder × actually played / left"
2. **Matched results**: played matches are matched to your match history by "time + teammate names" to fill in win/loss and rating change
3. **Backtest**: applies the current rules to your past finished matches and shows how the matches that would have had a reminder actually turned out

Example:

```
1. 判斷紀錄統計
   共 N 場判斷：打 X 場、退 Y 場
   建議打　：實際打 …、實際退 …
   建議退　：實際打 …、實際退 …
2. 打了的場次對回結果
   建議打：… 場 … 勝 … 敗（…%），分數 +…
3. 回測：過去的場次套用目前規則（不含隊友近期勝率規則）
   場數 …
   會建議打：… 場（勝率 …%），分數 +…
   會建議退：… 場（勝率 …%），分數 -…
     └ 0 抓：… 場（…%），分數 -…
→ 若這些場都退出，估計少掉 … 分
```

- How "play / leave" is recorded: match started → "play"; left before the start or **closed the game** → "leave"
- Duplicate entries are skipped automatically (same teammates or one character different, within 15 minutes); the raw log file is never modified

Limitations:
- Matches you left never appear in the API, so they **only accumulate in the local log from when you started using the overlay**
- The backtest does not include the "teammate's last-20 win rate" rule or the blacklist
- "Leave" means leaving before the opponents' info appears, which costs no rating

#### 5-1 "Teammate learning a class" from your own record

On entry the overlay logs how many of each teammate's last 20 matches were on this class, and Rule effects in Match analysis matches that to the results. Matches from before you started using the overlay can be backfilled (uses the API: each teammate's history is fetched back to 20 matches before your earliest match together, a few hundred to over a thousand calls depending on how many teammates you've had):

```
.venv\Scripts\python.exe -m tools.backfill_alt
```

- Can be interrupted and resumed; cap the calls for one run with `--max` (default 1500)
- Shares the rate limit with entry lookups and stops when today's remaining quota is low
- When finished, it lists your result and the big-data result for thresholds 0–5

### 6. Analyze a teammate

To check whether someone is "really bad" or "just had a bad game":

```
.venv\Scripts\python.exe -m tools.player_review TeammateName
.venv\Scripts\python.exe -m tools.player_review TeammateName --detail 3    # full stats for both teams in the last 3 matches
```

About 2 requests (your matches come from the local cache). Output:

```
== 所有同隊場次（N 場）
  MM-DD HH:MM 敗 -24 | 隊友 殺0 死3 傷60k | 你 殺1 死3 傷140k
  MM-DD HH:MM 勝 +31 | 隊友 殺2 死2 傷140k | 你 殺3 死2 傷140k
  …
  合計：… 勝 … 敗，分數 …
  贏的場：隊友 平均 殺… 死… 傷…k／你 傷…k
  輸的場：隊友 平均 殺… 死… 傷…k／你 傷…k

== 隊友 自己近 20 場：… 勝（…%），平均 殺… 死… 傷…k
   整季 … 場 勝率 …%，目前分數 …
```

(All matches together, with the teammate's and your kills/deaths/damage; totals; averages in wins vs. losses; the teammate's own last-20 record and season win rate.)

- The top also lists **full stats for all 6 players** in the most recent matches (kills, deaths, CC, damage dealt, damage taken, rating)
- A just-finished match may take 20–30 minutes to appear in the API
- Convinced they are bad → click "標記" on the floating panel next time you meet them

### 7. Decision rules

#### Hard reminders (any one triggers a reminder; all triggered ones are listed)

0. **The teammate is on your blacklist** (see "3-3 Blacklist")
1. **Your team has zero grabs** (including you) and **your own "zero-grab effect" is −5% or worse** → "當前隊友組合 0 抓技，較為弱勢"
   - Based on each player's own record: some players do fine with zero-grab lineups, in which case the details just say "不提醒" (no reminder)
   - Not applied when a teammate's class is unknown
2. **A teammate is 150+ points below you** (regardless of how high their rating is) → "當前隊友分數落差較大，需小心". Your rating comes from the in-game Solare panel, falling back to your profile, and to one API query if neither has it
3. **A teammate may be learning a class**: the class they're on appeared ≤ 2 times in their last 20 matches (0–5 adjustable on the Reminders page, `alt_max` in `RULES`; not checked with fewer than 10 recent matches) → "當前隊友可能在練角，需小心"
   - Ratings are shared across the family, so a new class is matched at the main class's rating
   - TW big data (869 top-ranked players): 1,542 such matches, win rate 7.3% below the player's usual; 12.6% below when the class wasn't played at all in the previous 20
   - NA big data (892 players): 1,998 such matches, 8.5% below; 12.3% below when not played at all
   - EU big data (846 players): 1,432 such matches, 5.6% below; 7.7% below when not played at all
   - KR big data (754 players): 1,183 such matches, 5.4% below; 8.2% below when not played at all
   - The class comes from the icon; when the icon isn't recognized, their most-played class is used, which never triggers this

#### Scored rules (total ≤ −2 → "當前隊友近期勝率偏低，需小心", teammates' recent win rate is low; off by default, turn it on in Reminders)

| Item | Points |
|---|---|
| Each teammate with a last-20 win rate < 40% (and ≥ 10 recent matches) | −1 |

- Teammate class **compatibility** is listed in the details (marked "參考", reference) and is not scored: compatibility computed from past matches does not predict later results (out-of-sample backtest split by time). Set `class_score` in `RULES` to score it (≥ +8% adds 1, ≤ −8% subtracts 1)
- The total's reminder text follows what actually scored most: compatibility (or a tie) → "當前隊友相性不佳，需小心", otherwise → "當前隊友近期勝率偏低，需小心"

- A teammate's class comes from the **class icon**; awakening/succession follows the branch ratio for that class in their last 20 matches. When the icon isn't recognized, their most-played class + branch over the last 20 matches is used
- When the class is known but the branch isn't, and the two branches have different grab counts, the grab shows "抓?" and the zero-grab rule is not applied
- All thresholds are in `RULES` in `solare/advisor.py`
- **Practice matches** (rating change 0) are excluded from compatibility, recent win rates, and analysis; the local cache still keeps them

### 8. API query usage

- Each player gets one `/players` call (rating + last 50 matches: recent win rate and the learning-a-class check use the latest 20, all 50 give the usual numbers for Review); **about 5 per match** (2 teammates, plus 3 enemies after the start)
- **Read names accurately before querying, rather than querying more to get lucky**:
  - OCR merges two passes (original image, white-text-only); among a player's spellings the longest wins (OCR often drops characters, e.g. a spelling missing a middle character → the full spelling)
  - In English names, a `0` between letters becomes `O`, Roman numerals like `Ⅱ` become `II`, and trailing noise is removed; the API is case-insensitive
  - Only the most likely spelling is queried; the next one is tried only if it is not found, **at most 2 per player**; querying stops once both teammates are found
  - Only when there is a single spelling and the player is not found is one more `l↔I` swap tried
  - Players already queried in the same match are never re-queried (including your teammates after the start)
- Limits: 60 per minute, 5,000 per day. The program uses a 60-second sliding window of **at most 55**, and honors `Retry-After` when throttled
- Querying stops when fewer than 30 remain for the day
- **A tray notification after every match** shows that match's query count and the remaining quota; compatibility recalculation after a match is logged separately and not counted toward the next match
- Match data is cached locally; the analysis tools and the recalculation only fetch new matches (usually 1 request)

---

## Project Structure

| Path | Contents |
|---|---|
| `app.py` | Overlay main program (floating panel, HP-bar canvas, tray icon) |
| `solare/advisor.py` | Decision rules, class / grab tables, API, profile (also a CLI: `profile` / `classes` / `check`) |
| `solare/detector.py` | Screen detection (score bar, waiting text, voice panel, team panels, Solare panel rating) |
| `solare/session.py` | Name verification, queries, blacklist, compatibility recalculation, decision log |
| `solare/history.py` | Local match cache (only fetches new matches; re-fetches on a new season) |
| `solare/capture.py`, `solare/ocr.py` | Screen copy, Windows OCR |
| `tools/review_decisions.py` | Matches left / matched results / backtest |
| `tools/backfill_alt.py` | Backfill "teammate learning a class" counts for past matches (see 5-1) |
| `tools/player_review.py` | Analyze a teammate |
| `tools/record_samples.py` | Record game-screen samples (for calibrating detection regions; saved to `samples/`) |
| `tools/replay_samples.py` | Replay the detection flow on samples |
| `tools/build_icon_fingerprints.py` | Build class icon fingerprints from old screenshots |
| `tools/build_class_matrix.py` | (Developer tool) Fetches records of top-ranked players per class and builds the class-vs-class compatibility table `solare/class_matrix_<server>.json` (statistics only, shipped with the program); `--update` adds each already-fetched player's latest 50 matches and rebuilds |
| `solare/icons.py` | Class icon recognition and learning |
| `solare/i18n.py` | Display text (Traditional Chinese / English) and English class names |
| `solare/layout.py` | Automatic calibration: derives every detection region from screen size and UI scale |
| `solare/mainwin.py` | Main window (Home, Settings, Reminders, Match analysis, Streaming, About) |
| `solare/app.ico` | Program icon (desktop shortcut, main window, tray dot) |
| `tools/make_shortcut.py` | Creates the desktop shortcut |
| `tools/build_exe.py` | Packages the exe (with self-check and zip) |
| `solare/selftest.py` | Self-check (`--selftest`) |
| `solare/bulk.py` | Bulk backtest data fetching (class rankings, player matches) |
| `solare/backtest.py` | Bulk backtest calculations and reports |
| `solare/analysis.py` | Match analysis calculations (filters, overview, class tables, zero grabs, sessions) |
| `solare/review.py` | Review: each player this match vs their own usual on the same class and rating band (plus across all bands) |
| `solare/survival.py` | Time alive: measures the team-panel HP bars every second during a match and works out who went down when in each round |
| `solare/obs.py` | Local web page for OBS streaming (Browser source) |
| `solare/names.py` | Players you've met and misread-name mappings (fast matching of OCR names) |
| `solare/icon_fingerprints.json` | Class icon fingerprints (team panel `side`, voice panel `voice`; numbers only, not images) |
| `config.json` | Family name, server, display language, thresholds and reminder switches, floating panel position, rating read from the game, blacklist (see "3-5 Settings") |
| `config_說明.txt` | Short description of each `config.json` field (Traditional Chinese) |
| `config.example.json` | Example settings file (defaults, no personal data) |
| `cache/profile_<server>_<name>.json` | Profile (class compatibility, zero-grab effect) |
| `cache/history_<server>_<name>.json` | Match cache (stored per server; old TW files without a server code are renamed and reused automatically) |
| `cache/decisions.jsonl` | Per-match verdicts (including how many recent matches each teammate played on this class), query counts, recalculation log |
| `cache/alt_counts_<server>_<name>.json`, `cache/alt_backfill_<server>/` | Backfilled teammate class counts, and the teammate matches fetched for them (only match numbers and their class) |
| `cache/debug/` | OCR debug captures, `ocr.txt`, `events.txt` (only the last 7 days are kept at startup), `app.log` (trimmed to its last part once over 1MB); `hp/<match start>/`: team-panel captures every second during a match (last 5 matches only) |
| `cache/survival_<server>.jsonl` | For Review: per-second HP-bar record and team-panel names for each match; never uploaded |
| `cache/icons/` | Personal class icon samples (fingerprints, at most 40 per class); `pending.json` holds icons still waiting for that match to appear in the API |
| `solare/class_matrix_<server>.json` | Big-data compatibility tables (TW, NA, EU, KR, JP, ASIA, SA so far; statistics only) |
| `cache/bulk_<server>/` | (Developer) Ranking lists and player matches fetched to build the tables |
| `cache/norms_<server>.json` | For Review: usual numbers per class (overall and per rating band) for teammates and opponents you looked up (averages of damage/min, kills, deaths, CC, and match counts); never uploaded |
| `cache/names_<server>.json` | Players you've met (name and last-seen date only), OCR misread mappings; used to fix misread names, no ratings or match data, never uploaded |

Tests: `.venv\Scripts\python.exe -m pytest -q tests`

`.gitignore` excludes personal data: `config.json` (family name, blacklist), `cache/` (matches, decision log, debug captures), `samples/` (game screens), and `.venv/`.
The API key is stored in `config.json` (never uploaded).

---

## Notes

### Known limitations

- **Game clients in other languages**: waiting, reading teammates, match start, and leaving are all detected without relying on text (verified by replaying with the Chinese keywords switched off); only reading your own rating from the Solare panel needs its title text, which you can add for your language under `keywords` in `config.json` (otherwise one API query is used)
- The analysis tools and profile building accept `--region`; without it they use `region` from `config.json` (TW if unset)
- Class code 17 = 莎亦 is inferred from API data
- Other aspect ratios (4:3, 16:10, 5:4) follow the same rules but haven't been verified on real screens; with a very small UI (e.g. 1280×720 at 50%) the text may be too small for reliable OCR
- With multiple monitors at different scaling, the HP-bar info may be offset
- A just-finished match may take 20–30 minutes to appear in the API
- Dates of early-season matches from the API are unreliable (some are recorded with a later date), so the match-analysis chart uses match order; date filters and session stats may be off for that period
- **Only tested with a Traditional Chinese game client**: name reading and screen detection (queue, voice panel, Solare panel) are tuned for the Traditional Chinese game screens. Japanese, Korean and other client languages aren't supported yet. If you'd like to help, send the 3 screenshots described under bug reports (queue screen, voice panel after entering, both teams' match info). The big-data compatibility table and API lookups don't depend on the client language
- **Awakening vs. succession can't be seen**: both use the same class icon, so the branch is guessed from how often that player used each branch of the class in their last 20 matches; if they play the other branch this time or switch during the match, the program can't tell (grab count and compatibility may be off). Fix it manually on the floating panel
- Voice-panel icon fingerprints are still incomplete (some classes have no template); unrecognized icons fall back to recent records, and each match (including leaving before it starts) adds more
- Down Attack sits behind Cloudflare, which blocks Python's default User-Agent; the program sends `BDO-Solare-Overlay/0.1`

### Troubleshooting

| Problem | Cause / fix |
|---|---|
| No rating or grab info for anyone, and the floating panel says "查詢失敗" (query failed) in red | API key not set correctly → see "1-2" under Installation |
| Name misread, player not found | Edit the name on the floating panel and press Enter |
| A teammate joined voice late and was missed | The program keeps reading until the match starts; enter the name manually if it is still missing |
| Cannot type in the floating panel | Click the name box first; press Enter when done (focus returns to the game automatically) |
| HP-bar info does not disappear | The game must be in the foreground when the match ends (it clears about 8 s after leaving); or click "Clear canvas" on the main window's Home page (also in the orange dot's right-click menu) |
| HP-bar info is misplaced | After changing resolution or UI size, calibration happens automatically once the score bar is seen on entry; if it's still off, please report it (with a screenshot and the resolution / uiScale from `GameOption.txt`) |
| Screenshots don't capture the overlay | The overlay is excluded from capture by default (so it never blocks detection). To report a problem, set `"show_in_screenshot": true` in `config.json`, restart, and capture with **Win + Shift + S**; set it back to `false` afterwards |
| Want to know which step didn't trigger | Check `cache/debug/events.txt` (times of entering, match start, leaving, focus changes, game closed, manual queries) |
| Want to know what OCR read | Check `cache/debug/`: the captures for each name read (`*_panel.png`, `*_left.png`, `*_right.png`) and `ocr.txt` |
| The program seems frozen (no response, `events.txt` stops updating) | Type q in cmd or close the cmd window and restart; to report it, run `.venv\Scripts\py-spy.exe dump --pid <PID>` to see where it is stuck (`pip install py-spy` first) |

---

Data source: **Down Attack**
