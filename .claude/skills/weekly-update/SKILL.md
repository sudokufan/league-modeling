---
name: weekly-update
description: Record a week of MTG league results from EventLink round photos and produce the standings poster. Use whenever the user uploads/points to photos of EventLink round results (screens showing "MATCH RESULTS", Player #1/#2 and game scores) and wants the week added and a poster made — e.g. "here are this week's photos", "add week 3", "week's results are on the Desktop". Also handles the final season-complete poster after playoffs.
---

# Weekly league update

Turn EventLink round photos into updated JSON + a standings poster, then deliver it.
All scoring reuses `simulate.py`, so the poster always agrees with the dashboard.

Paths (repo root = `/Users/home/Code/league-modeling`):

- Poster renderer: `automation/poster_landscape.py` (run with `.venv/bin/python`)
- Portrait poster: `automation/poster.py`, verified by `automation/verify_poster.py`
- Match ingest: `automation/add_matches.py`
- Week report: `automation/week_report.py` (night standings, eliminations, odds, open weeks,
  Player of the Year lock)
- Player of the Year poster + year standings: `automation/player_of_year.py`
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

Make **both** posters every week (user request, 2026-11-27): the landscape one
(standings + week-by-week grid) and the portrait standings poster.

Regular week:
`.venv/bin/python automation/poster_landscape.py --week <N> --out "<icloud>/<season_folder>/week<NN>-<mmmDD>.png"`

- `<icloud>` = `poster_output_dir`; `<season_folder>` from the league's theme.
- Filename matches existing convention, e.g. `week03-sep25.png` (date from EXIF).
- Before rendering, add the night's date (from EXIF) to `week_dates` in the
  league JSON; add future dates too when the schedule is known (they label the
  still-to-play columns).
- It checks every colour pairing against WCAG AA before drawing and raises on a
  failure (`--check` prints the contrast table). It also asserts the counted
  tiles add up to each player's points. If either fails, fix it — don't send.
- Look at the render before sending: names/decks fit, nothing collides.

Final / season-complete poster (after playoffs):
`.venv/bin/python automation/poster_landscape.py --final --out "<...>/final.png"`

- Top places follow `playoffs` in the league JSON (record the playoff results
  there first); the champion gets the crown and the gold name.

Player of the Year poster (user request, 2026-11-28): after **week 10 of the
last league of the year** (the third league created that year; the report's
"Player of the Year" section only appears in that league), also render
`.venv/bin/python automation/player_of_year.py --year <YYYY> --out "<icloud>/<YYYY>-player-of-the-year.png"`
and send it with the weekly posters. It covers the year's top eight (ties at
8th included).
Its season colours come from **that year's** three leagues' themes (their
booster-pack palettes), never 2026's purple/green/blue. If it stops because
a league has no theme or two colours are too alike, add the theme (or a
`year_colour`) — don't hard-code colours.

Portrait poster (every week, alongside the landscape one), saved next to it as
`week<NN>-<mmmDD>-portrait.png`:
`.venv/bin/python automation/poster.py --week <N> --out "<...>"` (`--final --champion "<key>"`
for the season-complete one), then verify it with
`.venv/bin/python automation/verify_poster.py "<png>"` — it measures banner
geometry, title size, arrow/deck colours and row alignment against the
reference design; fix `poster.py` until it PASSes before sending.

### 9. Deliver

- Always present both PNGs in the chat (primary channel) — send them with
  SendUserFile so they reach the phone.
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
  6. **Player of the Year** — only in the last league of the year, and only
     in the week the report says "Newly locked": tell the user who is now
     locked as Player of the Year. Otherwise don't mention Player of the Year
     at all, and never in the year's first two leagues (user request,
     2026-11-28).
  Keep the commentary short: a line on anything notable (big movers, long
  shots who are still technically alive, how absences shift the odds).
- Do NOT text Martin or run `automation/deliver.py` — the user sends the poster
  to Martin themselves each week.

### 10. Offer to commit

Offer to commit the updated league JSON (and decks/name_map if changed) with a
message like "season 3 week 3". Don't commit the poster PNG (it lives in iCloud).

## Poster semantics (landscape; handled by poster_landscape.py)

- Ranking: best-N score, then OMW%, then GW%.
- Tiles: each night's points, shaded along the season's colours. Gold pill =
  undefeated night. Hollow = a night outside the best-N, decided in date order
  (first N count; later a night only counts if it beats the lowest counted
  night, which it replaces — earliest of a tie). Dot = didn't play. Dashed =
  still to play.
- Honours between position and name: 🏆 per undefeated night, 👑 for the
  reigning champion (`theme.reigning_champion`) or, on the final poster, the
  playoff winner — whose name is also gold.
- Season colours come from the theme (`bar_top`/`bar_bottom`, optional
  `tile_low`/`tile_high`).
- Display names: first name only, disambiguated to the full key on collisions.
- Everyone is included; layout auto-fits the roster.
