#!/usr/bin/env python3
"""Render the landscape standings poster: standings plus a week-by-week grid.

The portrait poster (poster.py) is kept as the legacy design; this one reuses
its standings order, display names and emoji helpers so the two always agree.

Reading the grid:
  - Each tile is a night's match points, shaded light -> darker in the
    season's colour.
  - Gold tile with a trophy mark = undefeated night (won every round).
  - Hollow tile = a night that doesn't count towards the best-N total, worked
    out in date order: the first N nights count; after that a night only counts
    if it beats the lowest counted night, which it then replaces (the earliest
    of any tie). A night that merely equals the lowest doesn't lock anything in.
  - Dot = didn't play. Dashed tile = still to play.
  - Honours sit between position and name: one trophy per undefeated night,
    and the crown (reigning champion; the playoff winner on the final poster).

Final poster (--final): the top places follow the playoff results stored in the
league JSON, arrows show movement from regular-season seeding, and the crown
goes to the champion (the standings leader if the league had no playoffs).

Every colour pairing is checked against WCAG 2.2 AA (4.5:1 text, 3:1 meaningful
graphics) before anything is drawn; a failing theme raises instead of rendering.
"""
import argparse
import os
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import simulate  # noqa: E402
import poster as legacy  # noqa: E402

S = 2                      # supersample factor; output is 2x the layout size
W, H = 1683, 1190          # layout units (A4 landscape, same pixel area as portrait)

WHITE = (255, 255, 255)
INK = (17, 24, 32)
DECK = (70, 80, 92)
MUTED = (96, 106, 118)          # dates
HOLLOW_TEXT = (100, 109, 121)   # number on a night that doesn't count
HOLLOW_EDGE = (138, 146, 157)   # outline of a night that doesn't count
ABSENT = (138, 146, 157)        # didn't-play dot / still-to-play dashes
GOLD_TILE = (232, 189, 88)      # undefeated night
SHOW_CROWN = True               # crown beside the champion's gold nameplate
UP_GREEN = legacy.UP_GREEN
DOWN_RED = legacy.DOWN_RED


# ---- Colour maths (sRGB <-> OKLab) and WCAG contrast -----------------------
def _lin(c):
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _gam(c):
    c = 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
    return max(0, min(255, round(c * 255)))


def to_oklch(rgb):
    r, g, b = (_lin(v) for v in rgb)
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m_ = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s_ = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    bb = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    import math
    return L, math.hypot(a, bb), math.atan2(bb, a)


def from_oklch(L, C, h):
    import math
    a, b = C * math.cos(h), C * math.sin(h)
    l_ = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    r = 4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_
    g = -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_
    bl = -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_
    return tuple(_gam(min(1, max(0, v))) for v in (r, g, bl))


def contrast(c1, c2):
    def lum(c):
        r, g, b = (_lin(v) for v in c)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    hi, lo = sorted((lum(c1), lum(c2)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def season_ramp(theme, rounds=4):
    """Tile fills for 0, 3, 6 ... points, travelling along the season's banner
    gradient: low scores take the light end's hue (bar_bottom), high scores
    move towards the other end's hue (bar_top) - e.g. Strixhaven blue -> green,
    Lorwyn teal -> purple. A near-black end has no hue, so that season stays
    in one hue. The ramp ends at the best score short of undefeated (9 in a
    four-round season, 6 in a three-round one), since undefeated is gold.
    Lightness is stepped independently of hue so every step keeps dark text:
    the top step stops at a medium shade so a strong night never reads as
    dark/bad, and gold stays the top colour."""
    import math
    _, c_lo, h_lo = to_oklch(theme["bar_bottom"])
    _, c_hi, h_hi = to_oklch(theme["bar_top"])
    if c_hi < 0.03:                       # black/grey end: keep the light end's hue
        c_hi, h_hi = c_lo, h_lo
    dh = (h_hi - h_lo + math.pi) % (2 * math.pi) - math.pi   # shortest way round
    top = 3 * (rounds - 1)
    fills = {}
    for k in range(0, top + 1, 3):
        t = k / top
        L = 0.965 - 0.265 * t ** 1.25          # light -> medium
        cscale = 0.18 + 0.82 * t ** 0.8        # greyish -> full season colour
        C = min(c_lo + (c_hi - c_lo) * t, 0.10) * cscale
        # hue eases in, so the low steps stay recognisably the starting colour
        fills[k] = from_oklch(L, C, h_lo + dh * t ** 1.6)
    return fills, {k: INK for k in fills}


def check_contrast(ramp_fill, ramp_text):
    """WCAG 2.2 AA: 4.5:1 for all text, 3:1 for graphics that carry meaning."""
    checks = [(f"{k}-point tile number", ramp_text[k], ramp_fill[k], 4.5) for k in ramp_fill]
    checks += [
        ("undefeated tile number / trophy mark / champion name", INK, GOLD_TILE, 4.5),
        ("title, names, positions, points", INK, WHITE, 4.5),
        ("deck names", DECK, WHITE, 4.5),
        ("dates", MUTED, WHITE, 4.5),
        ("uncounted night number", HOLLOW_TEXT, WHITE, 4.5),
        ("movement up (arrow + number)", UP_GREEN, WHITE, 4.5),
        ("movement down (arrow + number)", DOWN_RED, WHITE, 4.5),
        ("uncounted night outline", HOLLOW_EDGE, WHITE, 3.0),
        ("didn't-play dot / to-play outline", ABSENT, WHITE, 3.0),
    ]
    failures = [f"{name}: {contrast(fg, bg):.2f} < {need}" for name, fg, bg, need in checks
                if contrast(fg, bg) < need]
    if failures:
        raise ValueError("WCAG contrast failures:\n  " + "\n  ".join(failures))
    return [(name, round(contrast(fg, bg), 2), need) for name, fg, bg, need in checks]


# ---- Drawing helpers (all coordinates in layout units) ----------------------
def s(v):
    return int(round(v * S))


def font(path, px):
    return ImageFont.truetype(path, s(px))


def text(d, xy, t, f, fill, anchor):
    d.text((s(xy[0]), s(xy[1])), t, font=f, fill=fill, anchor=anchor)


def rrect(d, box, r, fill=None, outline=None, width=1):
    x0, y0, x1, y1 = box
    d.rounded_rectangle((s(x0), s(y0), s(x1), s(y1)), radius=s(r),
                        fill=fill, outline=outline, width=s(width) if outline else 0)


def dashed_rrect(d, box, col, dash=5, gap=4):
    x0, y0, x1, y1 = box
    for a, b, horiz, c in ((x0 + 6, x1 - 6, True, y0), (x0 + 6, x1 - 6, True, y1),
                           (y0 + 6, y1 - 6, False, x0), (y0 + 6, y1 - 6, False, x1)):
        p = a
        while p < b:
            q = min(p + dash, b)
            seg = (s(p), s(c), s(q), s(c)) if horiz else (s(c), s(p), s(c), s(q))
            d.line(seg, fill=col, width=s(1.5))
            p = q + gap


def trophy_mark(d, cx, cy, h, col):
    """A small flat trophy silhouette, so undefeated tiles are marked by shape
    as well as colour (WCAG 1.4.1)."""
    u = h / 12
    d.pieslice((s(cx - 4 * u), s(cy - 9 * u), s(cx + 4 * u), s(cy - 1 * u)), 0, 180, fill=col)
    d.rectangle((s(cx - 4 * u), s(cy - 6 * u), s(cx + 4 * u), s(cy - 5 * u)), fill=col)
    for sx in (-1, 1):
        d.arc((s(cx + sx * 4.6 * u - 2 * u), s(cy - 6.2 * u), s(cx + sx * 4.6 * u + 2 * u), s(cy - 2.2 * u)),
              -90 if sx > 0 else 90, 90 if sx > 0 else 270, fill=col, width=max(1, s(1.1 * u)))
    d.rectangle((s(cx - 0.8 * u), s(cy - 1.5 * u), s(cx + 0.8 * u), s(cy + 1 * u)), fill=col)
    d.rounded_rectangle((s(cx - 3.2 * u), s(cy + 1 * u), s(cx + 3.2 * u), s(cy + 2.8 * u)),
                        radius=s(0.6 * u), fill=col)


# ---- Data -------------------------------------------------------------------
def counted_weeks(scores, n):
    """Weeks that count towards best-n, decided in date order (see module doc)."""
    counted = []
    for w, sc in enumerate(scores, 1):
        if sc is None:
            continue
        if len(counted) < n:
            counted.append((w, sc))
            continue
        low = min(c[1] for c in counted)
        if sc > low:
            counted.remove(next(c for c in counted if c[1] == low))
            counted.append((w, sc))
    return {w for w, _ in counted}


def undefeated(stats, player, week, score):
    rec = stats["per_week_records"].get(week, stats["per_week_records"].get(str(week), {})).get(player)
    if rec:
        return rec["l"] == 0 and rec["d"] == 0 and rec["w"] == stats["rounds_in_week"].get(week, 0)
    # Leagues stored as weekly totals only: undefeated == the maximum possible
    return score == 3 * stats["rounds_per_week"]


def playoff_places(raw):
    """[1st, 2nd, 3rd, 4th] from the league's playoff results, or None."""
    po = raw.get("playoffs")
    if not po or "final" not in po:
        return None

    def wl(m):
        a, b = m["player_a"], m["player_b"]
        return (a, b) if m["games_a"] > m["games_b"] else (b, a)
    first, second = wl(po["final"])
    third, fourth = wl(po["third_place"]) if "third_place" in po else (None, None)
    return [p for p in (first, second, third, fourth) if p]


def week_label(raw, w):
    iso = (raw.get("week_dates") or {}).get(str(w))
    if not iso:
        return ""
    import datetime
    dt = datetime.date.fromisoformat(iso)
    return f"{dt.day} {dt.strftime('%b')}"


# ---- Render -------------------------------------------------------------------
def render(league_id, week=None, final=False, out=None):
    cfg = legacy.load_json(os.path.join(HERE, "automation_config.json"))
    deck_cfg = legacy.load_json(os.path.join(HERE, "decks.json"))
    themes = cfg["poster_themes"]
    theme = {**themes["_default"], **themes.get(league_id, {})}
    info = simulate.get_league_info(league_id)
    active = simulate.load_leagues_config()["active_league"] == league_id
    decks = deck_cfg["decks"] if active else deck_cfg.get("archive", {}).get(league_id, {})

    rounds = simulate.load_league_data(league_id=league_id)["config"].get("rounds_per_week", 3)
    ramp_fill, ramp_text = season_ramp(theme, rounds)
    check_contrast(ramp_fill, ramp_text)

    raw = simulate.load_league_data(league_id=league_id)
    if week is None:
        week = simulate.derive_stats(raw)["weeks_completed"]
    has_matches = bool(raw.get("matches"))
    order, stats = legacy.standings_order(raw, max_week=week if has_matches else None)
    stats["rounds_per_week"] = raw["config"].get("rounds_per_week", 3)
    ws, n, total_weeks = stats["weekly_scores"], stats["best_of_n"], stats["total_weeks"]

    # Movement arrows and the crown
    move = {}
    if final:
        places = playoff_places(raw)
        if places:
            seeds = [p for p in order if p not in set(raw.get("playoff_ineligible", []))]
            move = {p: seeds.index(p) - i for i, p in enumerate(places)}
            order = places + [p for p in order if p not in places]
        crown_player = order[0]
    else:
        if has_matches and week > 1:
            prev_order, _ = legacy.standings_order(raw, max_week=week - 1)
            played_before = {p for m in raw["matches"] if m["week"] < week
                             for p in (m["player_a"], m.get("player_b")) if p}
            prev = {p: i for i, p in enumerate(prev_order) if p in played_before}
            move = {p: prev[p] - i for i, p in enumerate(order) if p in prev}
        crown_player = theme.get("reigning_champion")

    disp = legacy.display_names(order)
    trophies = {p: sum(1 for w, sc in enumerate(ws[p], 1)
                       if sc is not None and w <= week and undefeated(stats, p, w, sc))
                for p in order}

    img = Image.new("RGB", (s(W), s(H)), WHITE)
    d = ImageDraw.Draw(img)

    # ---- Season stripe: the theme gradient as a thin full-bleed band (decorative)
    top, bot = theme["bar_top"], theme["bar_bottom"]
    grad = Image.new("RGB", (s(W), 1))
    for x in range(s(W)):
        t = x / (s(W) - 1)
        grad.putpixel((x, 0), tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)))
    img.paste(grad.resize((s(W), s(12))), (0, 0))

    # ---- Fonts
    hf = font(legacy.BELEREN_BOLD, 17)
    sub = font(legacy.MPLANTIN, 13)
    namef = font(legacy.BELEREN_BOLD, 22)
    deckf = font(legacy.MPLANTIN, 16)
    numf = font(legacy.BELEREN_BOLD, 22)
    tilef = font(legacy.BELEREN_BOLD, 19)
    ptsf = font(legacy.BELEREN_BOLD, 28)
    movef = font(legacy.BELEREN_BOLD, 15)

    # ---- Geometry. The honours slot is as wide as the most icons anyone has;
    # name and deck columns are as wide as the longest entries; the whole
    # table is then centred under the centred title.
    icon = 22
    icons = max(trophies[p] + (SHOW_CROWN and p == crown_player) for p in order)
    honours_w = icons * (icon + 3) - 3 if icons else 0
    name_w = max(d.textlength(disp[p], font=namef) for p in order) / S
    deck_w = max([d.textlength(decks.get(p, ""), font=deckf) for p in order] + [0]) / S
    wk_pitch, tile_w = 104, 88
    pos_off = 70
    name_off = pos_off + 20 + (honours_w + 16 if honours_w else 0)
    deck_off = name_off + name_w + 18
    grid_off = (deck_off + deck_w + 44) if deck_w else (name_off + name_w + 44)
    grid_w = (total_weeks - 1) * wk_pitch + tile_w
    table_w = grid_off + grid_w + 100
    left = (W - table_w) / 2
    move_x, pos_x, honours_r = left + 14, left + pos_off, left + name_off - 14
    name_x, deck_x, wk_x0, pts_r = left + name_off, left + deck_off, left + grid_off, left + table_w

    # Rows are capped in height so a small league doesn't stretch down the
    # page; title, week header and rows move together, centred on the page.
    row_h = min(58, (H - 30 - 178) / len(order))
    shift = ((H - 30 - 178) - row_h * len(order)) / 2
    # ---- Title: centred, natural width, gently tracked caps
    title = info.get("display_name", f"{theme.get('display_name', league_id)} League").upper()
    tf = font(legacy.BELEREN_SC, 58)
    track = 0.06 * 58
    widths = [d.textlength(ch, font=tf) / S for ch in title]
    x = (W - sum(widths) - track * (len(title) - 1)) / 2
    for ch, cw in zip(title, widths):
        text(d, (x, 78 + shift), ch, tf, INK, "ls")
        x += cw + track

    # ---- Week numbers and dates over the grid (the dates double as the schedule)
    head_y = 138 + shift
    for w in range(1, total_weeks + 1):
        cx = wk_x0 + (w - 1) * wk_pitch + tile_w / 2
        text(d, (cx, head_y), str(w), hf, INK, "mm")
        text(d, (cx, head_y + 20), week_label(raw, w), sub, MUTED, "mm")

    y0 = 178 + shift
    tile_h = min(36, row_h - 10)
    trophy_em = legacy._emoji_image("\U0001F3C6", s(icon))
    crown_em = legacy._emoji_image("\U0001F451", s(icon - 2))

    for i, p in enumerate(order):
        cy = y0 + i * row_h + row_h / 2

        delta = move.get(p, 0)
        if delta:
            up = delta > 0
            col = UP_GREEN if up else DOWN_RED
            sz = 8.5
            tri = ([(move_x - sz, cy + sz * 0.6), (move_x + sz, cy + sz * 0.6), (move_x, cy - sz * 0.9)] if up else
                   [(move_x - sz, cy - sz * 0.6), (move_x + sz, cy - sz * 0.6), (move_x, cy + sz * 0.9)])
            d.polygon([(s(x), s(y)) for x, y in tri], fill=col)
            text(d, (move_x + 12, cy + 1), str(abs(delta)), movef, col, "lm")

        text(d, (pos_x, cy + 1), str(i + 1), numf, INK, "rm")

        # Honours, right-aligned to the name: crown nearest the name, trophies
        # stacking out towards the position number
        hx = honours_r
        badges = ([crown_em] if SHOW_CROWN and p == crown_player else []) + [trophy_em] * trophies[p]
        for em in badges:
            img.paste(em, (s(hx) - em.width, s(cy) - em.height // 2), em)
            hx -= em.width / S + 3

        base = cy + 8   # name and deck share a baseline
        if p == crown_player:
            # Champion's nameplate: dark name on the honours gold. Gold text on
            # white can't reach 4.5:1 without turning brown, so the gold goes
            # behind the name instead.
            nw = d.textlength(disp[p], font=namef) / S
            rrect(d, (name_x - 9, cy - 15, name_x + nw + 9, cy + 15), 8, fill=GOLD_TILE)
        text(d, (name_x, base), disp[p], namef, INK, "ls")
        if decks.get(p):
            text(d, (deck_x, base), decks[p], deckf, DECK, "ls")

        counted = counted_weeks(ws[p][:week], n)
        assert sum(ws[p][w - 1] for w in counted) == simulate.best_n_score(ws[p][:week], n), p

        for w in range(1, total_weeks + 1):
            x0 = wk_x0 + (w - 1) * wk_pitch
            box = (x0, cy - tile_h / 2, x0 + tile_w, cy + tile_h / 2)
            tcx = x0 + tile_w / 2
            sc = ws[p][w - 1] if w - 1 < len(ws[p]) else None
            if w > week:
                dashed_rrect(d, box, ABSENT)
            elif sc is None:
                d.ellipse((s(tcx - 2.5), s(cy - 2.5), s(tcx + 2.5), s(cy + 2.5)), fill=ABSENT)
            elif w not in counted:
                rrect(d, box, 7, fill=WHITE, outline=HOLLOW_EDGE, width=1.5)
                text(d, (tcx, cy + 1), str(sc), tilef, HOLLOW_TEXT, "mm")
            elif undefeated(stats, p, w, sc):
                rrect(d, box, 7, fill=GOLD_TILE)
                num_w = d.textlength(str(sc), font=tilef) / S
                trophy_mark(d, tcx - num_w / 2 - 5, cy + 1, 15, INK)
                text(d, (tcx + 7, cy + 1), str(sc), tilef, INK, "mm")
            else:
                shade = min(max(ramp_fill), sc // 3 * 3)   # draws (e.g. 7 = 2-0-1) shade with the step below
                rrect(d, box, 7, fill=ramp_fill[shade])
                text(d, (tcx, cy + 1), str(sc), tilef, ramp_text[shade], "mm")

        text(d, (pts_r, cy + 1), str(simulate.best_n_score(ws[p][:week], n)), ptsf, INK, "rm")

    if out is None:
        out = os.path.join("/tmp", f"{league_id}-{'final' if final else f'week{week:02d}'}-landscape.png")
    out = os.path.expanduser(out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    img.save(out)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--league", default=None, help="league id (default: active)")
    ap.add_argument("--week", type=int, default=None, help="standings after this week (default: latest)")
    ap.add_argument("--final", action="store_true", help="season-complete poster (playoff order, champion crown)")
    ap.add_argument("--out", default=None, help="output PNG path")
    ap.add_argument("--check", action="store_true", help="print the WCAG contrast table and exit")
    args = ap.parse_args()
    league_id = args.league or simulate.load_leagues_config()["active_league"]
    if args.check:
        cfg = legacy.load_json(os.path.join(HERE, "automation_config.json"))["poster_themes"]
        theme = {**cfg["_default"], **cfg.get(league_id, {})}
        rounds = simulate.load_league_data(league_id=league_id)["config"].get("rounds_per_week", 3)
        for name, ratio, need in check_contrast(*season_ramp(theme, rounds)):
            print(f"  {'PASS' if ratio >= need else 'FAIL'}  {ratio:>5.2f} (needs {need})  {name}")
        return
    print(render(league_id, week=args.week, final=args.final, out=args.out))


if __name__ == "__main__":
    main()
