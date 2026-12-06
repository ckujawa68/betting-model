"""Comparing prices on different numbers (spreads and totals).

DraftKings at -3.5 and BetMGM at -4 are different bets, but they can be compared once we know how often a game
lands on each number in between. These tables give the chance that the final margin (spreads) or total lands exactly
on each whole number, by league. They are rough and deliberately conservative (from long-run published margin
distributions); conversions are used only across 1.5 points or less, where the error stays small.

  shift(league, market, from_point, to_point)  probability a bet gains moving its line from from_point to to_point
                                               (for the side whose line it is: more points for a spread side, a
                                               lower total for an over); a push counts as half a win
  fair_line(league, market, point, prob)       the line where that side would be a 50/50 bet, from its no-vig prob
"""
import math

# chance the final margin lands exactly on a given whole number (both directions combined is not needed: margin
# from the side's point of view, so |m| is used)
_NFL_KEYS = {3: 0.090, 7: 0.060, 10: 0.040, 6: 0.035, 4: 0.035, 14: 0.035, 1: 0.030, 17: 0.025, 13: 0.022, 2: 0.020}


def margin_mass(league, m):
    """P(final margin == m) for a side, at a whole number m (rough, by league)."""
    a = abs(int(round(m)))
    if league in ("nfl", "cfb", "ufl"):
        if league == "nfl" or league == "ufl":
            return 0.012 if a == 0 else _NFL_KEYS.get(a, 0.018 if a < 21 else 0.010)
        return {3: 0.060, 7: 0.045, 10: 0.030}.get(a, 0.022 if a < 24 else 0.012)   # college football: flatter
    if league in ("cbb", "wcbb"):
        return 0.034 if a <= 6 else 0.030 if a <= 12 else 0.024 if a <= 20 else 0.015
    if league in ("nba", "wnba"):
        return 0.033 if a <= 8 else 0.028 if a <= 14 else 0.020
    if league in ("nhl", "chky"):
        return {0: 0.0, 1: 0.32, 2: 0.18, 3: 0.12}.get(a, 0.05)      # regulation + OT, ties decided
    return 0.03


def total_mass(league, t):
    """P(final total == t) at a whole number t (rough, by league)."""
    t = int(round(t))
    if league in ("nhl", "chky"):
        return {3: 0.07, 4: 0.11, 5: 0.14, 6: 0.14, 7: 0.11, 8: 0.08, 9: 0.05}.get(t, 0.03)
    if league in ("nfl", "ufl"):
        return {41: 0.040, 43: 0.035, 44: 0.040, 47: 0.040, 51: 0.035, 37: 0.035, 40: 0.030}.get(t, 0.025)
    if league == "cfb":
        return 0.022
    if league in ("cbb", "wcbb"):
        return 0.022
    if league in ("nba", "wnba"):
        return 0.019
    if league in ("mlb", "cbase"):
        return {7: 0.10, 8: 0.10, 9: 0.09, 6: 0.09, 10: 0.08}.get(t, 0.05)
    return 0.02


def _mass(league, market, x):
    return total_mass(league, x) if market == "totals" else margin_mass(league, x)


def shift(league, market, from_point, to_point):
    """Probability gained (negative = lost) by moving a side's line from from_point to to_point.
    Spreads: points are the side's own spread (+4.5 -> +5.5 gains). Totals: give the line as seen by an OVER bet
    with the sign flipped by the caller (an over gains when the total goes down): use over_shift/under_shift."""
    if from_point is None or to_point is None:
        return 0.0
    lo, hi = sorted((float(from_point), float(to_point)))
    if hi - lo < 1e-9:
        return 0.0
    gain = 0.0
    m = math.floor(lo)
    while m <= math.ceil(hi):
        if lo < m < hi:
            gain += _mass(league, market, -m if market == "spreads" else m)
        elif abs(m - lo) < 1e-9 or abs(m - hi) < 1e-9:
            gain += _mass(league, market, -m if market == "spreads" else m) / 2   # landing on it is a push
        m += 1
    return gain if to_point > from_point else -gain


def side_shift(league, market, side, from_point, to_point):
    """Probability gained for a bet on `side` when its line moves from from_point to to_point.
    Spreads: the side's own points. Totals: the total (an over gains when it drops, an under when it rises)."""
    if market == "totals":
        g = shift(league, market, from_point, to_point)
        return -g if side == "over" else g
    return shift(league, market, from_point, to_point)


def fair_line(league, market, side, point, prob):
    """Line at which `side` would be a 50/50 bet, given its no-vig probability `prob` at `point`.
    Walks half a point at a time (at most 6 points)."""
    if point is None or prob is None:
        return None
    step = 0.5
    p, x = float(prob), float(point)
    for _ in range(12):
        if abs(p - 0.5) < 0.004:
            break
        # make the side worse when p > 0.5 (fewer points / higher over line), better when p < 0.5
        direction = -1 if p > 0.5 else 1
        nx = x + direction * step * (1 if market == "spreads" or side == "under" else -1)
        g = side_shift(league, market, side, x, nx)
        if p > 0.5 and p + g < 0.5 or p < 0.5 and p + g > 0.5:
            frac = (0.5 - p) / g if g else 0
            x = x + (nx - x) * frac
            p = 0.5
            break
        p, x = p + g, nx
    return round(x, 2)
