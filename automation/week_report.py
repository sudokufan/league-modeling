#!/usr/bin/env python3
"""Text report to go with a week's poster.

Prints, for the given week (default: latest):
  - the night's standings (match points, then that night's OMW, then GW%)
  - who is newly eliminated this week, and who was already out
  - who has mathematically clinched a top-N spot (and, when --away is given,
    who clinches if those absences hold)
  - who is still alive for the playoffs, with Monte Carlo odds
  - how many "open weeks" each contender has left: weeks that still add to
    their best-N in full because they've played fewer than N weeks
  - in the last league of the year only: whether anyone is locked as Player of
    the Year (see player_of_year.py), and whether that happened this week

Known future absences can be fed into the odds with --away, e.g.
  --away "Alex D:9" --away "Liam TC:10"
"""
import argparse
import os
import random
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import simulate  # noqa: E402
import player_of_year  # noqa: E402


def stats_upto(raw, week):
    return simulate.derive_stats({**raw, "matches": [m for m in raw["matches"] if m["week"] <= week]})


def eliminated(stats, players):
    """Players whose best possible best-N is below what `playoff_spots` others
    already have locked in (best-N never goes down). Same rule as the dashboard."""
    ws, n = stats["weekly_scores"], stats["best_of_n"]
    ineligible = set(stats.get("playoff_ineligible", []))
    floor = {p: simulate.best_n_score(ws[p], n) for p in players if p not in ineligible}
    spots = stats["playoff_spots"]
    out = set()
    for p in players:
        ceiling = simulate.max_possible_best7(
            ws[p], stats["weeks_completed"], stats["total_weeks"], n, stats["rounds_per_week"])
        others = sorted((v for q, v in floor.items() if q != p), reverse=True)
        if p in ineligible or (len(others) >= spots and ceiling < others[spots - 1]):
            out.add(p)
    return out


def ceiling(stats, p, away=None):
    """Best possible best-N for p, skipping any remaining weeks p is marked away."""
    ws, n = stats["weekly_scores"], stats["best_of_n"]
    done, total = stats["weeks_completed"], stats["total_weeks"]
    left = [w for w in range(done + 1, total + 1) if p not in (away or {}).get(w, set())]
    scores = [s for s in ws[p] if s is not None] + [stats["rounds_per_week"] * 3] * len(left)
    return sum(sorted(scores, reverse=True)[:n])


def week_formats(stats, players, away, w, rounds=None):
    """{rounds: most undefeated records possible} for week w over every turnout
    that could happen. Swiss with r rounds and t players leaves at most
    ceil(t / 2^r) perfect records (byes included). `rounds` forces a format."""
    present = len([p for p in players if p not in (away or {}).get(w, set())])
    out = {}
    for t in range(2, present + 1):
        r = simulate.rounds_for_turnout(t, stats["rounds_per_week"])
        if rounds is None or r == rounds:
            out[r] = max(out.get(r, 0), -(-t // 2 ** r))
    return out


def clinched(stats, players, away=None, rounds=None):
    """Players guaranteed a top-`playoff_spots` finish whatever happens: fewer than
    `playoff_spots` eligible rivals can even reach their current best-N (best-N
    never goes down). Ties count as threats, so no tiebreak is assumed.

    Rivals who can only get there with an undefeated night compete for the few
    undefeated records a night allows (one, when 3 rounds means 8 or fewer), so
    at most that many of them count. `rounds` assumes every remaining week is
    played over that many rounds."""
    ws, n = stats["weekly_scores"], stats["best_of_n"]
    ineligible = set(stats.get("playoff_ineligible", []))
    eligible = [p for p in players if p not in ineligible]
    done, total = stats["weeks_completed"], stats["total_weeks"]
    formats = {w: week_formats(stats, players, away, w, rounds) for w in range(done + 1, total + 1)}
    if not all(formats.values()):
        return set()
    slots = sum(max(f.values()) for f in formats.values())

    def best(q, perfect):
        # q's best-N if they attend every week they can, scoring a perfect night
        # (perfect=True) or the best non-perfect night (one draw) in each.
        add = [max(3 * r - (0 if perfect else 2) for r in formats[w])
               for w in formats if q not in (away or {}).get(w, set())]
        return sum(sorted([s for s in ws[q] if s is not None] + add, reverse=True)[:n])

    hi = {q: (best(q, False), best(q, True)) for q in eligible}
    out = set()
    for p in eligible:
        floor = simulate.best_n_score(ws[p], n)
        rivals = [q for q in eligible if q != p]
        sure = sum(hi[q][0] >= floor for q in rivals)
        needs_perfect = sum(hi[q][0] < floor <= hi[q][1] for q in rivals)
        if sure + min(needs_perfect, slots) < stats["playoff_spots"]:
            out.add(p)
    return out


def night_standings(raw, stats, week):
    rec = defaultdict(lambda: {"w": 0, "l": 0, "d": 0, "gw": 0, "gl": 0})
    for m in raw["matches"]:
        if m["week"] != week:
            continue
        a, b, ga, gb = m["player_a"], m.get("player_b"), m["games_a"], m["games_b"]
        sides = [(a, ga, gb)] + ([(b, gb, ga)] if b else [])
        for p, x, y in sides:
            r = rec[p]
            r["gw"] += x
            r["gl"] += y
            if not b and x == 0 and y == 0:
                r["l"] += 1
            elif x > y:
                r["w"] += 1
            elif y > x:
                r["l"] += 1
            else:
                r["d"] += 1
    omw = stats["per_week_omw"].get(week, {})
    pts = lambda p: rec[p]["w"] * 3 + rec[p]["d"]
    gwp = lambda p: rec[p]["gw"] / max(1, rec[p]["gw"] + rec[p]["gl"])
    order = sorted(rec, key=lambda p: (pts(p), omw.get(p, 0), gwp(p)), reverse=True)
    return [(p, rec[p], pts(p)) for p in order]


def odds(stats, players, away, sims, seed):
    random.seed(seed)
    ws, n = stats["weekly_scores"], stats["best_of_n"]
    strengths = simulate.calculate_all_strengths(stats["overall_stats"])
    ineligible = set(stats.get("playoff_ineligible", []))
    spots = stats["playoff_spots"]
    done, total = stats["weeks_completed"], stats["total_weeks"]
    counts = defaultdict(int)
    for _ in range(sims):
        sc = {p: list(ws[p]) for p in players}
        week_data = []
        for w in range(done + 1, total + 1):
            active = [p for p in players if p not in away.get(w, set())
                      and random.random() < stats["attendance_prob"][p]]
            if len(active) < 2:
                for p in players:
                    sc[p].append(None)
                continue
            pts, recs, opps = simulate.simulate_week(active, strengths, stats["rounds_per_week"])
            week_data.append((recs, opps))
            for p in players:
                sc[p].append(pts.get(p))
        omw = simulate.compute_omw_for_sim(stats["per_week_omw"], week_data, players)
        table = sorted(players, key=lambda p: (simulate.best_n_score(sc[p], n), omw[p],
                                               stats["overall_stats"][p]["gwp"]), reverse=True)
        for p in [p for p in table if p not in ineligible][:spots]:
            counts[p] += 1
    return {p: 100 * counts[p] / sims for p in players}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--league", default=None)
    ap.add_argument("--week", type=int, default=None)
    ap.add_argument("--away", action="append", default=[], help='"Player:week" known absence')
    ap.add_argument("--sims", type=int, default=50000)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()

    league_id = args.league or simulate.load_leagues_config()["active_league"]
    raw = simulate.load_league_data(league_id=league_id)
    week = args.week or simulate.derive_stats(raw)["weeks_completed"]
    stats = stats_upto(raw, week)
    unofficial = set(raw.get("unofficial_players", []))
    players = [p for p in stats["players"] if p not in unofficial]
    ws, n = stats["weekly_scores"], stats["best_of_n"]
    total, spots = stats["total_weeks"], stats["playoff_spots"]

    print(f"== Week {week} night standings ==")
    for i, (p, r, pts) in enumerate(night_standings(raw, stats, week), 1):
        if p in unofficial:
            continue
        rec = f"{r['w']}-{r['l']}" + (f"-{r['d']}" if r["d"] else "")
        print(f"{i:>2}. {p:<12} {rec:<6} {pts:>2} pts  games {r['gw']}-{r['gl']}")

    out_now = eliminated(stats, players)
    out_before = eliminated(stats_upto(raw, week - 1), players) if week > 1 else set()
    print("\n== Eliminations ==")
    print("Newly eliminated:", ", ".join(sorted(out_now - out_before)) or "none")
    print("Already out:", ", ".join(sorted(out_before)) or "none")

    away = defaultdict(set)
    for a in args.away:
        name, w = a.rsplit(":", 1)
        away[int(w)].add(name.strip())
    in_now = clinched(stats, players)
    in_before = clinched(stats_upto(raw, week - 1), players) if week > 1 else set()
    print(f"\n== Clinched a top {spots} spot ==")
    print("Newly clinched:", ", ".join(sorted(in_now - in_before)) or "none")
    print("Already in:", ", ".join(sorted(in_before)) or "none")
    if week < total:
        if away:
            cond = clinched(stats, players, away) - in_now
            print("Clinched if the stated absences hold:", ", ".join(sorted(cond)) or "none")
        if stats["rounds_per_week"] > 3:
            when = "next week is" if total - week == 1 else "every remaining week is"
            three = clinched(stats, players, rounds=3) - in_now
            print(f"Clinched if {when} a three-rounder (8 or fewer):", ", ".join(sorted(three)) or "none")

    alive = [p for p in players if p not in out_now]
    if week < total:
        sim_players = [p for p in stats["players"] if p not in unofficial]
        prob = odds(stats, sim_players, away, args.sims, args.seed)
        print(f"\n== Alive for top {spots}: {len(alive)} ==")
        for p in sorted(alive, key=lambda p: (-prob[p], -simulate.best_n_score(ws[p], n))):
            ceiling = simulate.max_possible_best7(ws[p], week, total, n, stats["rounds_per_week"])
            pr = f"{prob[p]:.1f}%" if prob[p] >= 0.05 else "<0.1%"
            print(f"  {p:<12} {simulate.best_n_score(ws[p], n):>3} pts  max {ceiling:>3}  {pr}")

    remaining = total - week
    played = {p: sum(s is not None for s in ws[p]) for p in players}
    print(f"\n== Open weeks (played < {n}; {remaining} week(s) left) ==")
    if not any(v >= n for v in played.values()):
        print(f"Nobody has played {n} weeks yet - every week still counts in full for everyone.")
    else:
        locked = [p for p in alive if played[p] >= n]
        opened = [(p, min(n - played[p], remaining)) for p in alive if played[p] < n]
        print(f"Contenders with open weeks: {len(opened)}")
        for p, k in sorted(opened, key=lambda x: -x[1]):
            print(f"  {p:<12} {k} open (played {played[p]})")
        print("Locked in at", n, "(only improve by replacing a low week):", ", ".join(locked) or "none")

    if player_of_year.is_final_league(league_id):
        now = player_of_year.locked(league_id, week)
        before = player_of_year.locked(league_id, week - 1) if week > 1 else None
        print("\n== Player of the Year (last league of the year) ==")
        if now and now != before:
            print(f"Newly locked: {now}")
        elif now:
            print(f"Already locked: {now}")
        else:
            print("Not locked yet")


if __name__ == "__main__":
    main()
