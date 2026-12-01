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
| Idle (outside a match) | Only checks the **red/blue score bar** at the top of the screen (pure pixels, ~1 ms); reads your own rating while the Solare panel is open | Once per second; the panel is checked every 3 s (~5 ms) |
| Waiting to enter | "**正在等待其他參加者入場**" (waiting for other participants) appears at top center; if that text can't be read (other languages, covered), **the score bar is visible but neither team panel has appeared** also counts → the main panel pops up | — |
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

Run once in cmd (persists afterwards):

```
setx DA_API_KEY "da_live_your_key"
```

- Keep the key **in the environment variable only**; never write it into any file
- The program reads the environment variable first and falls back to the Windows user settings, so a cmd window opened before `setx` also works

#### 1-3 Build your profile (class compatibility)

```
.venv\Scripts\python.exe -m solare.advisor profile YourFamilyName --games 600 --min-rating 1350 --ref RefPlayerA --ref RefPlayerB
```

The first run fetches the whole season for you and each reference player (about 12 requests per player); later runs only fetch new matches. See "4. Analyze your class compatibility" for the parameters.

For servers other than TW, add `--region` (e.g. `--region NA`); once `region` is set in `config.json`, you no longer need it.

#### 1-4 Class icon fingerprints (optional)

The class icon fingerprint file `solare/icon_fingerprints.json` ships with the project; nothing to build. It is extended automatically after each match using that match's record (no API cost). If you have your own recorded screenshots, you can add a batch first:

```
.venv\Scripts\python.exe -m tools.build_icon_fingerprints
```

- Reads full frames in `samples/` and team-panel captures in `cache/debug/`, labeling each player's class from the local match cache
- Only fingerprints are stored (edge features of the icon's central emblem, 12×12 numbers), not images

### 2. Every session

#### 2-1 Start

Open a cmd window:

```
cd /d <project folder>
.venv\Scripts\python.exe app.py
```

- The first time, add your family name: `app.py YourFamilyName` (it is saved to `config.json` afterwards)
- Servers other than TW: `app.py YourFamilyName --region NA`. The server is also saved to `config.json`, so afterwards just run `app.py`
- Available servers: `TW` (default), `NA`, `EU`, `KR`, `JP`, `SA`, `ASIA`, `RU`, `TR`
- Nothing appears on screen at startup except an **orange dot** in the taskbar tray = monitoring
- cmd shows: `索拉雷 Overlay 監看中…  結束：按 Ctrl+C，或輸入 q 再按 Enter` (monitoring… quit with Ctrl+C, or type q and press Enter)
- If no API key is found at startup, a tray notification pops up

#### 2-2 Recommended order

1. After entering the game, **open the Solare panel once** (keep it open for 3+ seconds) → the program reads your current rating (used by the rating-gap rule)
2. Queue up → the main panel pops up while waiting to enter; a verdict appears about 1–2 seconds after a teammate joins the voice channel
3. Decide for yourself based on the reminders:
   - **Play**: after the match starts, info for both teams appears next to the HP bars, and after 5 seconds the main panel **collapses to one line** (number of opponents and how many weren't found); click "展開 ▾" (Expand) to restore it. It hides after you leave the arena
   - **Leave**: just **close the game**; the program records the match as "left"
4. About 8 seconds after the match ends and you leave the arena, the HP-bar info disappears and a tray notification shows the query count; your compatibility is then recalculated automatically

#### 2-3 Quit

- Press **Ctrl+C** in cmd, or type **q** and press Enter
- Or right-click the orange dot → "結束" (Quit)

#### 2-4 Orange-dot right-click menu

| Item | Action |
|---|---|
| 顯示／隱藏 (Show / Hide) | Manually open or hide the main panel |
| 清除畫布 (Clear canvas) | Manually clear the HP-bar info if it did not disappear by itself |
| 結束 (Quit) | Exit the program |

### 3. Screens and controls

#### 3-1 Main panel (while waiting to enter)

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

- **The top line is your own info**: rating, last-20 win rate, today's record (counted from 5 a.m.), and current win/losing streak; computed from the local match cache with no API cost
- **Reminders** (orange ⚠), one line per triggered rule:
  - "你標記過的玩家：name" (a player you marked; blacklist)
  - "當前隊友分數落差較大，需小心" (large rating gap with a teammate, be careful)
  - "當前隊友組合 0 抓技，較為弱勢" (your team has no grab skills, at a disadvantage)
  - "當前隊友近期勝率偏低，需小心" (teammates' recent win rate is low, be careful)
- With no reminders it shows green "目前沒有需要特別注意的地方" (nothing to watch out for); gray "資料不足，自行判斷" (not enough data, your call) when data is missing
- The **reasons** are listed below (which rule fired, points added or subtracted)
- With only one teammate known, the verdict is marked "（暫定）" (provisional) and updates when the second joins the voice channel
- Query failures are shown in red with the reason
- One row per teammate: name, class, awakening/succession, grab count, rating, how often they play that class, recent win rate on that class, win rate over the last 20 matches
- The main panel can be dragged; its position is remembered
- Closing the in-game voice panel does **not** close the main panel (the match only counts as started once the team panels appear)

> **Whether leaving after entering costs rating or accumulates a desertion penalty is not confirmed yet.** Use your own judgment.

#### 3-2 Manual corrections

| Situation | What to do |
|---|---|
| Name misread / not read | Click the name box, type the correct name, **press Enter** to query (works even before OCR has read anyone) |
| Wrong class | **Choose the class first, then awakening/succession**; the verdict is recalculated immediately. For single-form classes (悟空、智者、女大劍、神槍、探員、莎亦, as named in the class menu) the second menu is disabled |
| Opponent name misread (after the start) | Click "展開 ▾" (Expand) on the one-line panel, edit the name in the opponents section and **press Enter** to re-query; the HP-bar info updates too. "收合 ▴" (Collapse) at the top right of the full panel shrinks it again |

- **Only Enter triggers a query**; leaving the box does not submit (prevents WASD movement keys from being typed in and treated as a name)
- After Enter, **keyboard focus returns to the game automatically**
- Corrected names are remembered: if OCR reads the original misspelling again, it is replaced with your correction and not re-queried
- A manually chosen class is kept even after the second teammate appears and the list refreshes

#### 3-3 Blacklist

- The "**標記**" (mark) button at the right end of each teammate row: click to add them to the blacklist (it turns into a red "**取消標記**" (unmark)); click again to remove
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
- Your team is not always on the left (it depends on red or black sun side); the program decides by which panel contains your name
- Each HP-bar row only ever shows one line of info (different spellings read for the same row count as the same person)
- Players not found show their name and "查無紀錄" (no record); blacklisted players get a red "雷"
- **Your own row** is shown too (marked with a green "我" (me)): the rating comes from the in-game panel, class and win rate from the local match cache, **with no API query**
- **Opponent hints**: an opponent 150+ points above you → "⚠ 比你高 …" (… above you), and your lowest-rated teammate is marked "注意保護" (protect); an opponent 150+ points below you → "比你低 …，可優先針對" (… below you, focus target). Threshold `opp_gap`; can be turned off in the settings
- With `hint_language` set to `en`, all of these texts are shown in English
- Hidden while the game is in the background and shown again when you switch back; cleared after the match

#### 3-5 Settings (config.json)

`config.json` lives in the project folder and is created automatically with the default settings filled in (you can also copy the example `config.example.json` to `config.json` and edit it); a short description of each field is in `config_說明.txt` (Traditional Chinese) in the same folder and in the table below. You can adjust the fields below (all optional; omitted fields use the defaults):

```json
{
 "my_nick": "YourFamilyName",
 "region": "TW",
 "hint_language": "en",
 "rules": {"rating_gap_hard": 150, "opp_gap": 150, "zero_grab_remind": -0.05},
 "hints": {"blacklist": true, "rating_gap": true, "zero_grab": true,
           "recent_wr": true, "opp_high": true, "opp_low": true},
 "blacklist": ["PlayerA"],
 "show_in_screenshot": false
}
```

| Field | Meaning |
|---|---|
| `region` | Server: TW, NA, EU, KR, JP, SA, ASIA, RU, TR |
| `hint_language` | Overlay display language: `zh-TW` or `en` (reminders, reasons, class names, HP-bar info, menus) |
| `rules` | Thresholds, e.g. `rating_gap_hard` (how far below you a teammate must be to trigger a reminder), `opp_gap` (how far above/below you an opponent must be to show a hint), `zero_grab_remind` (how low your zero-grab effect must be to remind). Full list: `RULES` in `solare/advisor.py` |
| `hints` | On/off per reminder: `blacklist`, `rating_gap`, `zero_grab`, `recent_wr` (recent win rate), `opp_high` (opponent much higher, including "protect"), `opp_low` (opponent much lower) |
| `blacklist` | Blacklist (clicking "標記"/"Mark" on the main panel also writes here) |
| `show_in_screenshot` | When `true`, the overlay appears in screenshots (for bug reports); keep it `false` normally |

- Invalid values (text where a number is expected, a switch that isn't true/false, unknown fields) print a `[設定] …` notice in cmd at startup and fall back to the defaults
- You can edit it while the program is running: when the program saves, it only updates the fields it changed itself (rating, panel position, blacklist) and keeps your manual edits; thresholds, switches, and language take effect after a restart

### 4. Analyze your class compatibility

"Class compatibility" = **how much higher or lower your win rate is than usual when a given class is your teammate**. It is computed from your own match history, because compatibility depends on the class you play.

#### 4-1 Build / update your profile

```
.venv\Scripts\python.exe -m solare.advisor profile YourFamilyName --games 600 --min-rating 1350 --ref RefPlayerA --ref RefPlayerB
```

| Parameter | Meaning | Suggested |
|---|---|---|
| `--games` | Maximum number of matches to use | `600` (about one season) |
| `--min-rating` | Only use matches where your **pre-match rating ≥ this value** (teammate performance at low ratings is less informative) | `1350` |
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
YourFamilyName 的隊友職業相性（建立於 YYYY-MM-DD HH:MM；300 場、賽前分數 ≥ 1350；參考玩家 RefPlayerA, RefPlayerB）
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
3. 回測（≥ 1350 分的過去場次）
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
- Assumes "leaving after entering costs nothing" (not confirmed)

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
- Convinced they are bad → click "標記" on the main panel next time you meet them

### 7. Decision rules

#### Hard reminders (any one triggers a reminder; all triggered ones are listed)

0. **The teammate is on your blacklist** (see "3-3 Blacklist")
1. **Your team has zero grabs** (including you) and **your own "zero-grab effect" is −5% or worse** → "當前隊友組合 0 抓技，較為弱勢"
   - Based on each player's own record: some players do fine with zero-grab lineups, in which case the details just say "不提醒" (no reminder)
   - Not applied when a teammate's class is unknown
2. **A teammate is 150+ points below you** (regardless of how high their rating is) → "當前隊友分數落差較大，需小心". Your rating comes from the in-game Solare panel, falling back to your profile, and to one API query if neither has it

#### Scored rules (total ≤ −2 → "當前隊友近期勝率偏低，需小心", teammates' recent win rate is low)

| Item | Points |
|---|---|
| Each teammate with a last-20 win rate < 40% (and ≥ 10 recent matches) | −1 |

- Teammate class **compatibility** is listed in the details (marked "參考", reference) and is not scored: compatibility computed from past matches does not predict later results (out-of-sample backtest split by time). Set `class_score` in `RULES` to score it

- A teammate's class comes from the **class icon**; awakening/succession follows the branch ratio for that class in their last 20 matches. When the icon isn't recognized, their most-played class + branch over the last 20 matches is used
- When the class is known but the branch isn't, and the two branches have different grab counts, the grab shows "抓?" and the zero-grab rule is not applied
- All thresholds are in `RULES` in `solare/advisor.py`
- **Practice matches** (rating change 0) are excluded from compatibility, recent win rates, and analysis; the local cache still keeps them

### 8. API query usage

- Each player gets one `/players` call (rating + last 20 matches); **about 5 per match** (2 teammates, plus 3 enemies after the start)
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
| `app.py` | Overlay main program (main panel, HP-bar canvas, tray icon) |
| `solare/advisor.py` | Decision rules, class / grab tables, API, profile (also a CLI: `profile` / `classes` / `check`) |
| `solare/detector.py` | Screen detection (score bar, waiting text, voice panel, team panels, Solare panel rating) |
| `solare/session.py` | Name verification, queries, blacklist, compatibility recalculation, decision log |
| `solare/history.py` | Local match cache (only fetches new matches; re-fetches on a new season) |
| `solare/capture.py`, `solare/ocr.py` | Screen copy, Windows OCR |
| `tools/review_decisions.py` | Matches left / matched results / backtest |
| `tools/player_review.py` | Analyze a teammate |
| `tools/record_samples.py` | Record game-screen samples (for calibrating detection regions; saved to `samples/`) |
| `tools/replay_samples.py` | Replay the detection flow on samples |
| `tools/build_icon_fingerprints.py` | Build class icon fingerprints from old screenshots |
| `solare/icons.py` | Class icon recognition and learning |
| `solare/i18n.py` | Display text (Traditional Chinese / English) and English class names |
| `solare/layout.py` | Automatic calibration: derives every detection region from screen size and UI scale |
| `solare/icon_fingerprints.json` | Class icon fingerprints (team panel `side`, voice panel `voice`; numbers only, not images) |
| `config.json` | Family name, server, display language, thresholds and reminder switches, main panel position, rating read from the game, blacklist (see "3-5 Settings") |
| `config_說明.txt` | Short description of each `config.json` field (Traditional Chinese) |
| `config.example.json` | Example settings file (defaults, no personal data) |
| `cache/profile_<server>_<name>.json` | Profile (class compatibility, zero-grab effect) |
| `cache/history_<server>_<name>.json` | Match cache (stored per server; old TW files without a server code are renamed and reused automatically) |
| `cache/decisions.jsonl` | Per-match verdicts, query counts, recalculation log |
| `cache/debug/` | OCR debug captures, `ocr.txt`, `events.txt` |
| `cache/icons/` | Personal class icon samples (fingerprints, at most 40 per class) |

Tests: `.venv\Scripts\python.exe -m pytest -q tests`

`.gitignore` excludes personal data: `config.json` (family name, blacklist), `cache/` (matches, decision log, debug captures), `samples/` (game screens), and `.venv/`.
The API key lives only in the environment variable, never in a file.

---

## Notes

### Known limitations

- Whether leaving after entering costs rating or accumulates a desertion penalty: **not confirmed**
- **Game clients in other languages**: waiting, reading teammates, match start, and leaving are all detected without relying on text (verified by replaying with the Chinese keywords switched off); only reading your own rating from the Solare panel needs its title text, which you can add for your language under `keywords` in `config.json` (otherwise one API query is used)
- The analysis tools and profile building accept `--region`; without it they use `region` from `config.json` (TW if unset)
- Class code 17 = 莎亦 is inferred from API data
- Other aspect ratios (4:3, 16:10, 5:4) follow the same rules but haven't been verified on real screens; with a very small UI (e.g. 1280×720 at 50%) the text may be too small for reliable OCR
- With multiple monitors at different scaling, the HP-bar info may be offset
- A just-finished match may take 20–30 minutes to appear in the API
- Voice-panel icon fingerprints start out sparse; unrecognized icons fall back to recent records, and each match adds more
- Down Attack sits behind Cloudflare, which blocks Python's default User-Agent; the program sends `BDO-Solare-Overlay/0.1`

### Troubleshooting

| Problem | Cause / fix |
|---|---|
| No rating or grab info for anyone, and the main panel says "查詢失敗" (query failed) in red | API key not set correctly → see "1-2" under Installation |
| Name misread, player not found | Edit the name on the main panel and press Enter |
| A teammate joined voice late and was missed | The program keeps reading until the match starts; enter the name manually if it is still missing |
| Cannot type in the main panel | Click the name box first; press Enter when done (focus returns to the game automatically) |
| HP-bar info does not disappear | The game must be in the foreground when the match ends (it clears about 8 s after leaving); or right-click the orange dot → "清除畫布" (Clear canvas) |
| HP-bar info is misplaced | After changing resolution or UI size, calibration happens automatically once the score bar is seen on entry; if it's still off, please report it (with a screenshot and the resolution / uiScale from `GameOption.txt`) |
| Screenshots don't capture the overlay | The overlay is excluded from capture by default (so it never blocks detection). To report a problem, set `"show_in_screenshot": true` in `config.json`, restart, and capture with **Win + Shift + S**; set it back to `false` afterwards |
| Want to know which step didn't trigger | Check `cache/debug/events.txt` (times of entering, match start, leaving, focus changes, game closed, manual queries) |
| Want to know what OCR read | Check `cache/debug/`: the captures for each name read (`*_panel.png`, `*_left.png`, `*_right.png`) and `ocr.txt` |
| The program seems frozen (no response, `events.txt` stops updating) | Type q in cmd or close the cmd window and restart; to report it, run `.venv\Scripts\py-spy.exe dump --pid <PID>` to see where it is stuck (`pip install py-spy` first) |

---

Data source: **Down Attack**
