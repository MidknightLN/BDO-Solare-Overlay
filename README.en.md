# BDO Solare Overlay

[繁體中文](README.md) | **English**

An overlay for the Black Desert Online **Solare Arena** 3v3 that helps you decide whether a match is worth playing. **Data source: Down Attack** (Public Solare API).

- **While waiting to enter**: automatically reads your teammates' names from the voice-chat panel → queries Down Attack → shows "play" or "low win rate, consider leaving", with reasons
- **After the match starts**: next to each player's HP bar in the left/right team panels, shows their rating, class, grab-skill count, and recent win rate on that class
- **Blacklist**: teammates you've marked as bad get an immediate "leave" suggestion when you meet them again
- **After every match**: recalculates your "teammate class compatibility" from your latest results, and notifies you how many API queries the match used
- **Analysis tools**: your class compatibility, how many matches you left, how many points the rules saved, and whether a specific teammate is really bad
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

**Game settings**

- Display mode: **Windowed** or **Borderless windowed** (the overlay cannot draw over exclusive fullscreen)
- Detection regions are calibrated for a **2560×1369** game window; a very different window size needs recalibration
- **The game must be in the foreground** during detection (detection pauses and the HP-bar info hides when you switch to another window; both come back when you switch back)

---

## How It Works

Detection runs only while **the game is in the foreground** (it pauses when you switch away):

| Stage | How it is detected | Frequency / cost |
|---|---|---|
| Idle (outside a match) | Only checks the **red/blue score bar** at the top of the screen (pure pixels, ~1 ms); reads your own rating while the Solare panel is open | Once per second; the panel is checked every 3 s (~5 ms) |
| Waiting to enter | "**正在等待其他參加者入場**" (waiting for other participants) appears at top center → the main panel pops up | — |
| Reading teammates | Finds the "索拉雷競技場" (Solare Arena) header of the voice panel at the top right and reads the names below it (two passes: original image and white-text-only) | **Every 0.4 s** while waiting and before both teammates are found; back to once per second afterwards |
| Match start | The waiting text disappears **and both side team panels appear** (merely failing to read the waiting text does not count as a start) | Reads the team panels about 3 times, then stops |
| Leaving | The score bar is missing for 8 consecutive seconds, or **the game window is closed** (closing the game is how you leave) | — |

- A teammate is queried **as soon as their name first appears**; if they leave the voice channel later, the name already read is kept
- After the match starts, your teammates reuse the data from the waiting phase; only the 3 enemies are queried
- Screen reading only: no key input, no game memory access
- The overlay itself is excluded from screen capture, so it never blocks detection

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
.venv\Scripts\python.exe -m solare.advisor profile YourCharacter --games 600 --min-rating 1350 --ref RefPlayerA --ref RefPlayerB
```

The first run fetches the whole season for you and each reference player (about 12 requests per player); later runs only fetch new matches. See "4. Analyze your class compatibility" for the parameters.

### 2. Every session

#### 2-1 Start

Open a cmd window:

```
cd /d <project folder>
.venv\Scripts\python.exe app.py
```

- The first time, add your character name: `app.py YourCharacter` (it is saved to `config.json` afterwards)
- Nothing appears on screen at startup except an **orange dot** in the taskbar tray = monitoring
- cmd shows: `索拉雷 Overlay 監看中…  結束：按 Ctrl+C，或輸入 q 再按 Enter` (monitoring… quit with Ctrl+C, or type q and press Enter)
- If no API key is found at startup, a tray notification pops up

#### 2-2 Recommended order

1. After entering the game, **open the Solare panel once** (keep it open for 3+ seconds) → the program reads your current rating (used by the rating-gap rule)
2. Queue up → the main panel pops up while waiting to enter; a verdict appears about 1–2 seconds after a teammate joins the voice channel
3. Decide:
   - **Play**: after the match starts, info for both teams appears next to the HP bars, and the main panel hides after 5 seconds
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
⚠ 勝率偏低：建議退
你標記過的雷：PlayerA（黑名單）
[PlayerA     ] [蘭  ▼] [覺醒 ▼]  抓×1  1500分  常用100%  該職 45%(20場)  近20場 45%  [取消雷]
[PlayerB     ] [遊俠 ▼] [覺醒 ▼]  抓×1  1520分  常用90%   該職 60%(18場)  近20場 65%  [ 標雷 ]
已加入黑名單：PlayerA                                            資料來源：Down Attack
```

- The **verdict** is at the top: green "建議：打" (play) / red "⚠ 勝率偏低：建議退" (low win rate, consider leaving) / gray "資料不足，自行判斷" (not enough data, your call)
- The **reasons** are listed below (which rule fired, points added or subtracted)
- With only one teammate known, the verdict is marked "（暫定）" (provisional) and updates when the second joins the voice channel
- Query failures are shown in red with the reason
- One row per teammate: name, class, awakening/succession, grab count, rating, how often they play that class, recent win rate on that class, win rate over the last 20 matches
- The main panel can be dragged; its position is remembered
- Closing the in-game voice panel does **not** close the main panel (the match only counts as started once the team panels appear)

> The "leave" suggestion uses advisory wording: **whether leaving after entering costs rating or accumulates a desertion penalty is not confirmed yet**. Use your own judgment.

#### 3-2 Manual corrections

| Situation | What to do |
|---|---|
| Name misread / not read | Click the name box, type the correct name, **press Enter** to query (works even before OCR has read anyone) |
| Wrong class | **Choose the class first, then awakening/succession**; the verdict is recalculated immediately. For single-form classes (悟空、智者、女大劍、神槍、探員、莎亦, as named in the class menu) the second menu is disabled |

- **Only Enter triggers a query**; leaving the box does not submit (prevents WASD movement keys from being typed in and treated as a name)
- After Enter, **keyboard focus returns to the game automatically**
- Corrected names are remembered: if OCR reads the original misspelling again, it is replaced with your correction and not re-queried
- A manually chosen class is kept even after the second teammate appears and the list refreshes

#### 3-3 Blacklist

- The "**標雷**" (mark as bad) button at the right end of each teammate row: click to add them to the blacklist (it turns into a red "**取消雷**" (unmark)); click again to remove
- A blacklisted teammate → **immediate "leave" suggestion** (overrides every other rule), with the reason "你標記過的雷：name" (a player you marked)
- After the match starts, blacklisted players (including enemies) get a red "**雷**" mark next to their HP bar
- The list is stored in the `blacklist` field of `config.json` and can be edited directly
- Matching is case-insensitive; names of 3+ characters tolerate one OCR error (2-character names must match exactly to avoid false hits)
- Not sure whether someone is really bad? Check their record first with "6. Analyze a teammate"

#### 3-4 HP-bar info (after the match starts)

```
[75 PlayerC    ▬▬]▌1590  諾娃(繼)  抓×1  該職55%(20)
[68 PlayerA    ▬▬]▌雷 1500  蘭(覺)  抓×1  該職45%(20)
```

- A transparent canvas like Epic Pen: **click-through and not draggable**; a semi-transparent strip sits right next to each player's HP bar
- Content: **rating, class (usage share), grab count (green = has grabs, red = none), recent win rate on that class (match count)**
- The class is their **most-played class + branch over the last 20 matches**; a share below 100% is shown, e.g. `守護者(繼)70%`
- Your team is not always on the left (it depends on red or black sun side); the program decides by which panel contains your name
- Each HP-bar row only ever shows one line of info (different spellings read for the same row count as the same person)
- Players not found show their name and "查無紀錄" (no record); blacklisted players get a red "雷"
- Hidden while the game is in the background and shown again when you switch back; cleared after the match

### 4. Analyze your class compatibility

"Class compatibility" = **how much higher or lower your win rate is than usual when a given class is your teammate**. It is computed from your own match history, because compatibility depends on the class you play.

#### 4-1 Build / update your profile

```
.venv\Scripts\python.exe -m solare.advisor profile YourCharacter --games 600 --min-rating 1350 --ref RefPlayerA --ref RefPlayerB
```

| Parameter | Meaning | Suggested |
|---|---|---|
| `--games` | Maximum number of matches to use | `600` (about one season) |
| `--min-rating` | Only use matches where your **pre-match rating ≥ this value** (teammate performance at low ratings is less informative) | `1350` |
| `--ref` | **Reference players**: other players of the same class as you (e.g. same-class players on the leaderboard); repeatable. Their data fills in when your own sample for a class is small | 2–3 players |
| `--current-rating` | Set your current rating manually when it cannot be fetched | Usually not needed |

Example output:

```
YourCharacter：300 場，平時勝率 45.0%，參考玩家 ['RefPlayerA', 'RefPlayerB']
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
.venv\Scripts\python.exe -m solare.advisor classes YourCharacter
.venv\Scripts\python.exe -m solare.advisor classes YourCharacter --all    # include classes with too few samples
```

Offline; reads the profile you already built:

```
YourCharacter 的隊友職業相性（建立於 YYYY-MM-DD HH:MM；300 場、賽前分數 ≥ 1350；參考玩家 RefPlayerA, RefPlayerB）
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
| **判定** (verdict) | Whether this class adds 1 point, subtracts 1 point, or has no effect (—) in the entry decision |

- **Shrinkage**: small samples are pulled toward 0 (k = 10), so "3 wins in 3 matches" does not become +50%
  - Prior = sum of the reference players' win-rate differences ÷ (reference matches + 10)
  - Adjusted = (your win-rate difference × your matches + prior × 10) ÷ (your matches + 10)
- Classes with **own + reference < 8 matches** are not scored (only visible with `--all`, marked "樣本不足" (insufficient sample))
- The table shows rounded values; e.g. `+8.0%` may actually be +7.96%, which has not reached the +8% threshold
- Each class has only 5–40 matches, so the error is roughly ±10–15%: **treat it as a direction only**
- Compatibility is the average for **the class**, not for the person: if the class is good but the person is bad, use the blacklist
- You may already have left "obviously bad" combinations manually in the past, so the effect of bad classes may be **underestimated**

#### 4-4 "Zero-grab effect"

How much lower your win rate is than usual when your three-player team (including you) has **no class with a grab skill**. The grab table is `GRAB` in `solare/advisor.py` (number of grabs for each class's awakening/succession).

### 5. How many matches you left and how many points the rules saved

```
.venv\Scripts\python.exe -m tools.review_decisions YourCharacter
```

Usually 1 request (matches are cached locally). The output has three parts:

1. **Decision log stats**: every verdict the overlay recorded — **how many matches you left and played**, grouped by "suggested play / leave × actually played / left"
2. **Matched results**: played matches are matched to your match history by "time + teammate names" to fill in win/loss and rating change
3. **Backtest**: applies the current rules to your past finished matches and shows how the matches that would have been "leave" actually turned out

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
- The backtest does not include the "teammate's last-20 win rate" rule or the blacklist, and class compatibility is computed from the same matches, so results are optimistic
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
- Convinced they are bad → click "標雷" on the main panel next time you meet them

### 7. Decision rules

#### Hard rules (any one → suggest leaving immediately)

0. **The teammate is on your blacklist** (see "3-3 Blacklist")
1. **Your team has zero grabs** (including you); not applied when a teammate's class is unknown
2. **A teammate is 150+ points below you** (regardless of how high their rating is). Your rating comes from the in-game Solare panel, falling back to your profile

#### Scored rules (only when no hard rule fires; total ≤ −2 → suggest leaving)

| Item | Points |
|---|---|
| Each teammate of a **good class** (compatibility ≥ +8%) | +1 |
| Each teammate of a **bad class** (compatibility ≤ −8%) | −1 |
| Each teammate with a last-20 win rate < 40% (and ≥ 10 recent matches) | −1 |

- A teammate's class is their **most-played class + branch over the last 20 matches** (not just the latest match)
- All thresholds are in `RULES` in `solare/advisor.py`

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
| `config.json` | Character name, main panel position, rating read from the game, `blacklist`, `show_in_screenshot` |
| `cache/profile_<name>.json` | Profile (class compatibility, zero-grab effect) |
| `cache/history_<name>.json` | Match cache |
| `cache/decisions.jsonl` | Per-match verdicts, query counts, recalculation log |
| `cache/debug/` | OCR debug captures, `ocr.txt`, `events.txt` |

Tests: `.venv\Scripts\python.exe -m pytest -q tests`

`.gitignore` excludes personal data: `config.json` (character name, blacklist), `cache/` (matches, decision log, debug captures), `samples/` (game screens), and `.venv/`.
The API key lives only in the environment variable, never in a file.

---

## Notes

### Known limitations

- Whether leaving after entering costs rating or accumulates a desertion penalty: **not confirmed**
- Class code 17 = 莎亦 is inferred from API data
- Detection regions are calibrated for a 2560×1369 window
- With multiple monitors at different scaling, the HP-bar info may be offset
- A just-finished match may take 20–30 minutes to appear in the API
- Down Attack sits behind Cloudflare, which blocks Python's default User-Agent; the program sends `BDO-Solare-Overlay/0.1`

### Troubleshooting

| Problem | Cause / fix |
|---|---|
| No rating or grab info for anyone, and the main panel says "查詢失敗" (query failed) in red | API key not set correctly → see "1-2" under Installation |
| Name misread, player not found | Edit the name on the main panel and press Enter |
| A teammate joined voice late and was missed | The program keeps reading until the match starts; enter the name manually if it is still missing |
| Cannot type in the main panel | Click the name box first; press Enter when done (focus returns to the game automatically) |
| HP-bar info does not disappear | The game must be in the foreground when the match ends (it clears about 8 s after leaving); or right-click the orange dot → "清除畫布" (Clear canvas) |
| HP-bar info is misplaced | The game window size differs too much from 2560×1369; recalibration needed |
| Screenshots don't capture the overlay | The overlay is excluded from capture by default (so it never blocks detection). To report a problem, set `"show_in_screenshot": true` in `config.json`, restart, and capture with **Win + Shift + S**; set it back to `false` afterwards |
| Want to know which step didn't trigger | Check `cache/debug/events.txt` (times of entering, match start, leaving, focus changes, game closed, manual queries) |
| Want to know what OCR read | Check `cache/debug/`: the captures for each name read (`*_panel.png`, `*_left.png`, `*_right.png`) and `ocr.txt` |
| The program seems frozen (no response, `events.txt` stops updating) | Type q in cmd or close the cmd window and restart; to report it, run `.venv\Scripts\py-spy.exe dump --pid <PID>` to see where it is stuck (`pip install py-spy` first) |

---

Data source: **Down Attack**
