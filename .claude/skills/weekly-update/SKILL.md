---
name: weekly-update
description: Record a week of MTG league results from EventLink round photos and produce the standings poster. Use whenever the user uploads/points to photos of EventLink round results (screens showing "MATCH RESULTS", Player #1/#2 and game scores) and wants the week added and a poster made — e.g. "here are this week's photos", "add week 3", "week's results are on the Desktop". Also handles the final season-complete poster after playoffs.
---

# Weekly league update

Turn EventLink round photos into updated JSON + a standings poster, then deliver it.
All scoring reuses `simulate.py`, so the poster always agrees with the dashboard.

Paths (repo root = `/Users/home/Code/league-modeling`):

- Poster renderer: `automation/poster.py` (run with `.venv/bin/python`)
- Poster verify: `automation/verify_poster.py` (regression check vs reference metrics)
- Match ingest: `automation/add_matches.py`
- Week report: `automation/week_report.py` (night standings, eliminations, odds, open weeks)
- Delivery: `automation/deliver.py` (unused — the user texts Martin themselves)
- Data: `automation/decks.json`, `automation/name_map.json`, `automation/automation_config.json`
- League JSONs: `leagues/<id>.json`; active league id in `leagues_config.json`

## Where this runs (trigger & context)

This skill runs inside a **Claude Code session on the Mac in this repo** — that's
where the scripts, fonts, and data live. Plain Claude iOS/web chat is NOT Claude
Code and cannot see any of this.

Two working trigger flows (either is fine):

- **Remote Control (phone):** the user drives this Mac session from the Claude
  phone app and attaches the EventLink photos there; images attached in the
  remote session are readable directly. Requires the Mac on/awake and Full Disk
  Access. (This had an "unknown network error" for a while, then started working.)
- **Desktop photos:** the user drops the week's photos on the **Desktop** (via
  iCloud/Photos/AirDrop) and runs this from the Mac terminal. `~/Desktop` is
  readable because the terminal has Full Disk Access (required — without it
  `~/Desktop`/`~/Documents` are blocked, especially while locked).

Either way, order the rounds by photo capture time. Saying "here are this week's
photos" is enough to trigger this skill — no slash command needed.

## Procedure

### 1. Locate the photos

Photos may be attached in chat, or on disk. `~/Desktop` is TCC-protected — if a
read fails with "Operation not permitted", ask the user to move them into the repo
or iCloud folder, or to grant the terminal Full Disk Access. iCloud League folder
(readable) is `automation_config.json → poster_output_dir`.

### 2. Determine the week

Read each photo's capture time (this also orders the rounds):
`mdls -name kMDItemContentCreationDate <file>`.
The **date** identifies the week (e.g. all photos from one evening = that week).
Confirm the week number with the user if there's any doubt. One evening = 4 rounds
= 4 photos normally.

### 3. Read each photo → matches

EventLink screens are often photographed **upside down**. If so, rotate first:
`sips -r 180 <in> --out /tmp/rot.jpeg`, then read the rotated copy.
Each photo is ONE round. Columns are `Player #1 | game_a - game_b | Player #2`.
A row against "Bye" is a bye: `player_b = null`, games as shown (usually 2-0).
Order rounds 1..N by capture time (earliest = round 1).

### 4. Map names

EventLink shows full names; the league uses short keys. Translate via
`name_map.json`. For any name NOT in the map, apply the "FirstName LastInitial"
rule (e.g. "Jane Smith" → "Jane S") and **explicitly confirm with the user**
before proceeding; once confirmed, add it to `name_map.json`.

### 5. Apply deck changes (only if mentioned)

If the user said someone swapped decks, edit `automation/decks.json` accordingly.
Otherwise leave it — decks are sticky.

### 6. Write the matches

Pipe the confirmed matches (JSON list, short keys or full names both fine) to:
`.venv/bin/python automation/add_matches.py`
It validates names, skips duplicates (safe to re-run), and writes the active
league JSON. Use `--dry-run` first if unsure.

### 7. Confirm before writing

Show the total standings for this week's parsed matches and ask the
user to confirm. A single misread score corrupts standings — always get a thumbs-up.

### 8. Render the poster

Regular week:
`.venv/bin/python automation/poster.py --week <N> --out "<icloud>/<season_folder>/week<NN>-<mmmDD>.png"`

- `<icloud>` = `poster_output_dir`; `<season_folder>` from the league's theme.
- Filename matches existing convention, e.g. `week03-sep25.png` (date from EXIF).

Final / season-complete poster (11th, after playoffs):
`.venv/bin/python automation/poster.py --final --champion "<winner key>" --out "<...>/final.png"`

- `--champion` is the **playoff winner** (crown + gold name); most-total-points
  player's total is auto-gold. Get the playoff winner from `playoffs` in the
  league JSON or ask the user.

Landscape poster (standings + week-by-week grid; `poster.py` above is the
legacy portrait design):
`.venv/bin/python automation/poster_landscape.py --week <N> --out "<...>/week<NN>-<mmmDD>-landscape.png"`
(`--final` for the season-complete one; order and crown come from `playoffs`).

- Week dates come from `week_dates` in the league JSON — add the night's date
  (from EXIF) each week, and future dates when the schedule is known.
- It checks every colour pairing against WCAG AA before drawing and raises on a
  failure; `--check` prints the contrast table for a league's theme.

Then verify the portrait poster before sending — do NOT rely on eyeballing:
`.venv/bin/python automation/verify_poster.py "<png>"`
This measures banner geometry, title size, arrow/deck colours, and per-row
element alignment against the reference design and prints PASS/FAIL. If anything
FAILs, fix `poster.py` (or the theme) until it passes; only then deliver.

### 9. Deliver

- Always present the PNG in the chat (primary channel) — send it with
  SendUserFile so it reaches the phone.
- Then ALWAYS give the weekly report, unprompted (user request, 2026-11-13).
  Generate it with:
  `.venv/bin/python automation/week_report.py --week <N> [--away "Player:week" ...]`
  Pass `--away` for any future absences the user has mentioned (e.g. "Alex D:9");
  if none were mentioned, assume everyone attends. The reply covers:
  1. **The night's standings** — table of record, match points, games
     (sorted by points, then that night's OMW, then GW%).
  2. **Eliminations** — who was newly eliminated this week (and who was
     already out). Say "nobody yet" while there are none.
  3. **Clinched** — who has mathematically locked in a top-four spot (newly
     this week vs already in). Say "nobody yet" while there are none. If
     `--away` was passed, also give "clinched if those absences hold" —
     make clear that is conditional, not guaranteed. The report also lists who
     clinches if the next night is a three-rounder (8 or fewer, so only one
     player can go 3-0). (User request, 2026-11-20.)
  4. **Still alive for the top four** — only once eliminations have begun:
     how many and who, with current pts, max possible and simulated odds.
     Before then, skip this section.
  5. **Open weeks** — only once someone has played 7 weeks (best-7 lock-in):
     how many contenders still have open weeks and how many each, plus who
     is locked in. Before then, skip this section.
  Keep the commentary short: a line on anything notable (big movers, long
  shots who are still technically alive, how absences shift the odds).
- Do NOT text Martin or run `automation/deliver.py` — the user sends the poster
  to Martin themselves each week.

### 10. Offer to commit

Offer to commit the updated league JSON (and decks/name_map if changed) with a
message like "season 3 week 3". Don't commit the poster PNG (it lives in iCloud).

## Poster semantics (already handled by poster.py)

- Ranking: best-N score, then OMW%, then GW%.
- 🏆 trophy: one per completed week the player won every round (e.g. two perfect weeks = 🏆🏆).
- 👑 crown: reigning champion during the season (`theme.reigning_champion`);
  on the final poster it's the playoff winner (`--champion`).
- Gold: final poster only — champion's NAME gold; most-total-points player's total gold.
- Display names: first name only, disambiguated to the full key on collisions.
- Everyone is included (no 16-player cap); layout auto-fits the roster.
