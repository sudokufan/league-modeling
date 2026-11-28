#!/usr/bin/env python3
"""Player of the Year: the year's standings, the lock check, and the poster.

A player's year score is their best-N from each of that year's leagues, added
together (the same sum as the app's Cumulative page). Unofficial players are
left out. A year has LEAGUES_PER_YEAR leagues; the Player of the Year only
comes up during the last of them.

Lock check (used by week_report.py): a player is locked as Player of the Year
once their floor - finished leagues plus their current best-N, which can't go
down - beats every rival's ceiling, i.e. finished leagues plus the most that
rival could still reach this league. Someone who hasn't played this league yet
could still join, so a newcomer's ceiling counts too. Ties are not a lock.

The poster is the year's own design rather than any one season's: dark, with
gold for the honour, and a stripe of the year's season colours in order. The
season colours are never fixed: each comes from that league's booster-pack
theme in automation_config.json (2026 was Lorwyn purple, Strixhaven green,
Reality Fracture blue; another year gets its own leagues' palette). A league
without a theme, or two leagues whose colours are too alike to tell apart,
stops the render rather than falling back to a default. Each of the top eight's totals is a bar made of one segment per league,
in that league's colour and labelled with its score, so the colour is never
the only cue (WCAG 1.4.1). Every colour pairing is checked against WCAG 2.2 AA
before drawing, as on the weekly posters.

  .venv/bin/python automation/player_of_year.py --year 2026 --out <png>
"""
import argparse
import math
import os
import sys

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import simulate  # noqa: E402
import poster as legacy  # noqa: E402
from poster_landscape import (S, W, H, s, font, text, rrect, to_oklch, from_oklch,  # noqa: E402
                              contrast, undefeated)

LEAGUES_PER_YEAR = 3
TOP = 8

BG = (17, 19, 26)            # near-black ink
TEXT = (238, 234, 224)       # warm off-white
MUTED = (152, 158, 172)      # secondary text
RULE = (58, 63, 76)          # hairlines (decorative)
GOLD = (232, 189, 88)        # the honour: same gold as an undefeated night
SEG_TEXT = BG                # numbers inside the bar segments


# ---- Data -------------------------------------------------------------------
def year_leagues(year):
    """The year's leagues from leagues_config.json, oldest first."""
    cfg = simulate.load_leagues_config()
    return sorted((lg for lg in cfg["leagues"] if str(lg.get("created", "")).startswith(str(year))),
                  key=lambda lg: lg["created"])


def is_final_league(league_id):
    lg = simulate.get_league_info(league_id)
    year = str(lg["created"])[:4]
    ids = [x["id"] for x in year_leagues(year)]
    return league_id in ids and ids.index(league_id) == LEAGUES_PER_YEAR - 1


def _league_stats(league_id, upto=None):
    raw = simulate.load_league_data(league_id=league_id)
    if upto is not None:
        raw = {**raw, "matches": [m for m in raw["matches"] if m["week"] <= upto]}
    st = simulate.derive_stats(raw)
    st["rounds_per_week"] = raw["config"].get("rounds_per_week", 3)
    return raw, st


def year_table(year, upto=None):
    """{player: {...}} for the year, plus the ordered league infos.

    `upto` = {league_id: week} limits a league to its first weeks (for the
    week-by-week lock check)."""
    leagues = year_leagues(year)
    unofficial, rows = set(), {}
    for lg in leagues:
        raw, st = _league_stats(lg["id"], (upto or {}).get(lg["id"]))
        unofficial |= set(raw.get("unofficial_players", []))
        n = st["best_of_n"]
        for p in st["players"]:
            sc = st["weekly_scores"][p]
            r = rows.setdefault(p, {"seasons": {}, "total": 0, "nights": 0, "match_pts": 0, "undefeated": 0})
            b = simulate.best_n_score(sc, n)
            r["seasons"][lg["id"]] = b
            r["total"] += b
            r["nights"] += sum(x is not None for x in sc)
            r["match_pts"] += simulate.total_match_points(sc)
            r["undefeated"] += sum(1 for w, x in enumerate(sc, 1) if x is not None and undefeated(st, p, w, x))
    return {p: r for p, r in rows.items() if p not in unofficial}, leagues


def ranked(rows):
    """[(rank, player)], highest total first. Equal totals share a rank
    (shown as "6="); there is no year tiebreaker, so ties list alphabetically."""
    order = sorted(rows, key=lambda p: (-rows[p]["total"], p))
    out = []
    for i, p in enumerate(order):
        rank = out[-1][0] if out and rows[p]["total"] == rows[out[-1][1]]["total"] else i + 1
        out.append((rank, p))
    return out


def locked(league_id, week):
    """The player locked as Player of the Year after `week` of `league_id`, or None."""
    year = str(simulate.get_league_info(league_id)["created"])[:4]
    rows, _ = year_table(year, upto={league_id: week})
    raw, st = _league_stats(league_id, week)
    ws, n, total = st["weekly_scores"], st["best_of_n"], st["total_weeks"]
    rpw = st["rounds_per_week"]
    done = min(week, total)

    def ceiling(p):
        before = rows[p]["total"] - rows[p]["seasons"].get(league_id, 0)
        return before + simulate.max_possible_best7(ws.get(p, [None] * done), done, total, n, rpw)

    newcomer = simulate.max_possible_best7([None] * done, done, total, n, rpw)
    for p in rows:
        rivals = [ceiling(q) for q in rows if q != p] + [newcomer]
        if rows[p]["total"] > max(rivals):
            return p
    return None


# ---- Poster -----------------------------------------------------------------
def season_colour(theme):
    """One colour per league for its bar segment: the season's lead colour,
    lifted to a light tint so dark numbers read on it. That's `year_colour` if
    the theme sets one; otherwise the top banner colour, unless it is black
    (Reality Fracture, so blue) or only the season's accent (Nauctis's magenta,
    so its teal)."""
    if "year_colour" in theme:
        lead = theme["year_colour"]
    else:
        accent = theme.get("tile_accent")
        ends = [c for c in (theme["bar_top"], theme["bar_bottom"])
                if to_oklch(c)[1] >= 0.03 and list(c) != list(accent or [])]
        lead = ends[0] if ends else theme["bar_bottom"]
    _, c, h = to_oklch(lead)
    return from_oklch(0.80, min(max(c, 0.07), 0.12), h)


def check_contrast(seg_cols):
    checks = [(f"{name} segment number", SEG_TEXT, col, 4.5) for name, col in seg_cols]
    checks += [(f"{name} segment against background", col, BG, 3.0) for name, col in seg_cols]
    checks += [
        ("names, totals, title", TEXT, BG, 4.5),
        ("winner's name (gold)", GOLD, BG, 4.5),
        ("secondary text", MUTED, BG, 4.5),
    ]
    fails = [f"{n}: {contrast(a, b):.2f} < {need}" for n, a, b, need in checks if contrast(a, b) < need]
    if fails:
        raise ValueError("WCAG contrast failures:\n  " + "\n  ".join(fails))
    return [(n, round(contrast(a, b), 2), need) for n, a, b, need in checks]


def TOP_ROWS(rows):
    return sum(1 for r, _ in ranked(rows) if r <= TOP)


def full_names():
    """League key -> EventLink full name, for the winner's billing."""
    m = legacy.load_json(os.path.join(HERE, "name_map.json"))["map"]
    out = {}
    for full, key in m.items():
        if key not in out or full.istitle():
            out[key] = full
    return out


def tracked(d, x_centre, y, t, f, fill, track):
    widths = [d.textlength(ch, font=f) / S for ch in t]
    x = x_centre - (sum(widths) + track * (len(t) - 1)) / 2
    for ch, cw in zip(t, widths):
        text(d, (x, y), ch, f, fill, "ls")
        x += cw + track


def render(year, out):
    rows, leagues = year_table(year)
    if not rows:
        raise ValueError(f"No league results for {year} yet")
    themes = legacy.load_json(os.path.join(HERE, "automation_config.json"))["poster_themes"]
    segs = []
    for lg in leagues:
        if lg["id"] not in themes:
            raise ValueError(f"{lg['id']} has no poster theme: add its booster-pack colours first")
        th = {**themes["_default"], **themes[lg["id"]]}
        segs.append((lg["id"], th.get("display_name", lg.get("display_name", lg["name"])).replace(" League", ""),
                     season_colour(th)))
    check_contrast([(name, col) for _, name, col in segs])
    for i, (_, a, ca) in enumerate(segs):
        for _, b, cb in segs[i + 1:]:
            (L1, C1, h1), (L2, C2, h2) = to_oklch(ca), to_oklch(cb)
            dist = math.dist((L1, C1 * math.cos(h1), C1 * math.sin(h1)), (L2, C2 * math.cos(h2), C2 * math.sin(h2)))
            if dist < 0.05:     # 2026: Lorwyn purple vs Reality Fracture blue is 0.069 and reads fine
                raise ValueError(f"{a} and {b} colours are too alike to tell apart (OKLab distance "
                                 f"{dist:.3f}); set a 'year_colour' on one of their themes")

    standing = ranked(rows)
    top = [(r, p) for r, p in standing if r <= TOP]
    winner = top[0][1]
    disp = legacy.display_names(list(rows))     # disambiguate across everyone who played this year
    disp = {p: disp[p] for _, p in top}

    img = Image.new("RGB", (s(W), s(H)), BG)
    d = ImageDraw.Draw(img)

    # Stripe: the year's leagues as equal bands, in order and in the key's colours
    for i, (_, _, col) in enumerate(segs):
        d.rectangle((s(W * i / len(segs)), 0, s(W * (i + 1) / len(segs)), s(12)), fill=col)

    # Everything below moves together, centred on the page under the stripe
    row_h = 74
    content_h = 412 + TOP_ROWS(rows) * row_h
    oy = 12 + (H - 12 - content_h) / 2 - 5

    # ---- Heading and the winner
    tracked(d, W / 2, oy + 70, f"{year}  PLAYER OF THE YEAR", font(legacy.BELEREN_SC, 30), GOLD, 0.14 * 30)
    hero = full_names().get(winner, winner)
    hf = font(legacy.BELEREN_BOLD, 96)
    text(d, (W / 2, oy + 182), hero, hf, GOLD, "ms")
    w = rows[winner]
    facts = [f"{w['nights']} league nights", f"{w['match_pts']} match points"]
    if w["undefeated"]:
        facts.append(f"{w['undefeated']} undefeated night{'s' * (w['undefeated'] != 1)}")
    # MPlantin has no middle dot, so the separators are drawn
    ff, sep = font(legacy.MPLANTIN, 24), 34
    widths = [d.textlength(f, font=ff) / S for f in facts]
    x = W / 2 - (sum(widths) + sep * (len(facts) - 1)) / 2
    for i, (f, fw) in enumerate(zip(facts, widths)):
        text(d, (x, oy + 232), f, ff, TEXT, "ls")
        x += fw
        if i < len(facts) - 1:
            d.ellipse((s(x + sep / 2 - 2.5), s(oy + 223.5), s(x + sep / 2 + 2.5), s(oy + 228.5)), fill=MUTED)
            x += sep

    # ---- Table geometry
    namef = font(legacy.BELEREN_BOLD, 28)
    rankf = font(legacy.BELEREN_BOLD, 26)
    segf = font(legacy.BELEREN_BOLD, 19)
    totf = font(legacy.BELEREN_BOLD, 32)
    keyf = font(legacy.MPLANTIN, 19)
    name_w = max(d.textlength(disp[p], font=namef) for _, p in top) / S
    rank_w, gap, tot_w = 44, 26, 70
    bar_max = 860
    table_w = rank_w + gap + name_w + gap + bar_max + gap + tot_w
    left = (W - table_w) / 2
    rank_r = left + rank_w
    name_x = rank_r + gap
    bar_x = name_x + name_w + gap
    tot_r = left + table_w
    scale = bar_max / rows[winner]["total"]

    # Key: a swatch and name per league, over the bars
    key_y = oy + 310
    widths = [24 + 10 + d.textlength(name, font=keyf) / S for _, name, _ in segs]
    kx = bar_x
    for (_, name, col), kw in zip(segs, widths):
        rrect(d, (kx, key_y - 9, kx + 24, key_y + 9), 4, fill=col)
        text(d, (kx + 34, key_y + 1), name, keyf, TEXT, "lm")
        kx += kw + 30
    d.line((s(left), s(key_y + 30), s(tot_r), s(key_y + 30)), fill=RULE, width=s(1))

    bar_h = 40
    y0 = key_y + 30 + 14
    prev_rank = None
    for i, (rank, p) in enumerate(top):
        cy = y0 + i * row_h + row_h / 2
        tie = sum(r == rank for r, _ in standing) > 1
        label = f"{rank}=" if tie else str(rank)
        if rank != prev_rank or i == 0:
            text(d, (rank_r, cy + 1), label, rankf, MUTED if p != winner else GOLD, "rm")
        prev_rank = rank
        text(d, (name_x, cy + 1), disp[p], namef, GOLD if p == winner else TEXT, "lm")

        x = bar_x
        for lid, _, col in segs:
            v = rows[p]["seasons"].get(lid)
            if not v:
                continue
            wseg = v * scale
            rrect(d, (x, cy - bar_h / 2, x + wseg - 3, cy + bar_h / 2), 6, fill=col)
            label_w = d.textlength(str(v), font=segf) / S
            assert label_w + 8 <= wseg - 3, f"{p}: {v} doesn't fit its segment"
            text(d, (x + (wseg - 3) / 2, cy + 1), str(v), segf, SEG_TEXT, "mm")
            x += wseg
        text(d, (tot_r, cy + 1), str(rows[p]["total"]), totf, GOLD if p == winner else TEXT, "rm")

    # What the numbers are
    n = {simulate.derive_stats(simulate.load_league_data(league_id=lid))["best_of_n"] for lid, _, _ in segs}
    best = f"best {n.pop()} nights" if len(n) == 1 else "best nights"
    foot_y = y0 + len(top) * row_h + 34
    text(d, (W / 2, foot_y), f"Each player's {best} from each {year} league, added together",
         font(legacy.MPLANTIN, 19), MUTED, "ms")

    out = os.path.expanduser(out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    img.save(out)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--year", required=True)
    ap.add_argument("--out", default=None, help="output PNG path")
    ap.add_argument("--table", action="store_true", help="print the year's standings and exit")
    args = ap.parse_args()
    if args.table:
        rows, leagues = year_table(args.year)
        for rank, p in ranked(rows):
            r = rows[p]
            print(f"{rank:>3} {p:<12} {r['total']:>4}  " +
                  " ".join(f"{r['seasons'].get(lg['id'], '-'):>3}" for lg in leagues))
        return
    print(render(args.year, args.out or f"/tmp/{args.year}-player-of-the-year.png"))


if __name__ == "__main__":
    main()
