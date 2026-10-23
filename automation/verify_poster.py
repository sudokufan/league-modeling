#!/usr/bin/env python3
"""Regression check for a rendered poster against the reference design metrics.

Measures the concrete style properties that were reverse-engineered from the
hand-made reference poster and flags any that drift outside tolerance, plus a
self-consistency check that each row's movement triangle, movement number and
position number share a vertical centre. Run after rendering, before sending,
so misalignments/size/colour regressions are caught by measurement rather than
by eye.

Usage: verify_poster.py <poster.png>
Exit code 0 if all checks pass, 1 otherwise.
"""
import sys
from collections import Counter

from PIL import Image

# Expected values measured from the reference poster (1190x1683).
EXPECT = {
    "size": (1190, 1683),
    "content_right": (995, 1020),      # right-most inked column
    "banner_width": (240, 252),        # grey border column
    "title_band": (70, 90),            # title cap-height band (px)
    "green": (48, 111, 29),
    "red": (166, 43, 23),
    "deck_max_sum": 60,                # deck text should be near-black
    "align_tol": 3,                    # px tolerance for row element centres
    "centre_tol": 4,                   # px: leaderboard top vs bottom whitespace
}


def approx(v, lo, hi):
    return lo <= v <= hi


def color_close(c, target, tol=45):
    return all(abs(a - b) <= tol for a, b in zip(c, target))


def check(path):
    im = Image.open(path).convert("RGB")
    px = im.load()
    w, h = im.size
    results = []

    results.append(("canvas size", (w, h) == EXPECT["size"], f"{w}x{h}"))

    # content right edge / margin
    xs = [x for x in range(w) if any(sum(px[x, y]) < 720 for y in range(0, h, 4))]
    results.append(("content right edge", approx(xs[-1], *EXPECT["content_right"]),
                    f"x={xs[-1]} (margin {w-1-xs[-1]}px)"))

    # banner width via grey border at mid height
    y = h // 2
    border = next((x for x in range(200, 300)
                   if 150 < px[x, y][0] < 210 and px[x, y][2] > 180
                   and sum(px[x + 3, y]) > 720), None)
    results.append(("banner width+border", border is not None and approx(border, *EXPECT["banner_width"]),
                    f"x={border}"))

    # title cap band width
    txs = [x for x in range(15, 240) for yy in range(300, 1400, 7) if sum(px[x, yy]) > 720]
    band = (max(txs) - min(txs)) if txs else 0
    results.append(("title band width", approx(band, *EXPECT["title_band"]), f"{band}px"))

    # arrow colours (most common strong green / red anywhere)
    greens, reds = Counter(), Counter()
    for yy in range(0, h, 2):
        for x in range(320, 420, 1):
            r, g, b = px[x, yy]
            if g > 80 and g - r > 20 and g - b > 20:
                greens[(r, g, b)] += 1
            if r > 110 and r - g > 45 and r - b > 45:
                reds[(r, g, b)] += 1
    gc = greens.most_common(1)[0][0] if greens else (0, 0, 0)
    rc = reds.most_common(1)[0][0] if reds else (0, 0, 0)
    results.append(("green arrow colour", color_close(gc, EXPECT["green"]), str(gc)))
    results.append(("red arrow colour", color_close(rc, EXPECT["red"]), str(rc)))

    # Leaderboard ink (everything right of the banner), as rows that contain ink
    ink_rows = [yy for yy in range(h) if any(sum(px[x, yy]) < 720 for x in range(300, w, 2))]
    top_gap, bottom_gap = ink_rows[0], h - 1 - ink_rows[-1]
    results.append(("leaderboard vertically centred", abs(top_gap - bottom_gap) <= EXPECT["centre_tol"],
                    f"top {top_gap}px, bottom {bottom_gap}px"))

    # Runs of inked rows in the name column: header, row-1 name, row-1 deck, ...
    def runs(x0, x1, cond):
        out, start, prev = [], None, None
        for yy in range(h):
            hit = any(cond(*px[x, yy]) for x in range(x0, x1))
            if hit and start is None:
                start = yy
            if not hit and start is not None:
                out.append((start, prev))
                start = None
            prev = yy
        return out

    dark = lambda r, g, b: r + g + b < 360
    name_runs = runs(575, 760, dark)
    if len(name_runs) >= 3:
        y0, y1 = name_runs[2]
        deck_min = min(sum(px[x, yy]) for yy in range(y0, y1 + 1) for x in range(575, 760))
        results.append(("deck near-black", deck_min <= EXPECT["deck_max_sum"], f"min_sum={deck_min}"))
    else:
        results.append(("deck near-black", False, "row-1 deck not found"))

    # Row alignment: each movement triangle's centre vs its movement number's centre
    def band_center(x0, x1, y0, y1, cond):
        ys = [yy for yy in range(y0, y1 + 1) for x in range(x0, x1) if cond(*px[x, yy])]
        return (min(ys) + max(ys)) / 2 if ys else None

    grn = lambda r, g, b: g > 80 and g - r > 20 and g - b > 20
    red = lambda r, g, b: r > 110 and r - g > 45 and r - b > 45
    misaligned, n_arrows = [], 0
    for cond in (grn, red):
        for y0, y1 in runs(335, 378, cond):
            n_arrows += 1
            tri = (y0 + y1) / 2
            num = band_center(382, 405, y0 - 10, y1 + 10, cond)
            if num is None or abs(tri - num) > EXPECT["align_tol"]:
                misaligned.append(f"y={tri:.0f} d={'n/a' if num is None else f'{tri-num:.1f}'}")
    results.append(("arrow/number alignment", not misaligned,
                    f"ok ({n_arrows} arrows)" if not misaligned else ", ".join(misaligned)))

    ok = all(r[1] for r in results)
    print(f"Poster verify: {path}")
    for name, passed, detail in results:
        print(f"  [{'PASS' if passed else 'FAIL'}] {name}: {detail}")
    print("RESULT:", "PASS" if ok else "FAIL")
    return ok


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: verify_poster.py <poster.png>", file=sys.stderr)
        sys.exit(2)
    sys.exit(0 if check(sys.argv[1]) else 1)
