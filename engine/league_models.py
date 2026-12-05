"""Generic ratings models for the extra leagues (learning only; never a real-pick trigger).

For every extra league with saved finals (data/results), fits one margin rating per team plus home advantage
(sports/pro/ratings.py, the same engine as the NBA and NHL models) on this season's games, starting from last
season's ratings when its games are saved, and prices upcoming games that have a posted ESPN line:
  spread leagues (basketball, football): fair home spread, edge = posted home spread - fair (+ = model likes home)
  win-probability leagues (hockey, baseball, soccer): model home win probability vs the no-vig price, edge in
  percentage points (+ = model likes home); soccer prices home, draw and away from the margin.
Writes sports/extra/<league>/ratings_latest.json and status.json, and data/model_board/extra/<date>.json in the
model-board format (the hypothesis lab grades it as each league's model-gap track).
Usage: python engine/league_models.py [asof YYYY-MM-DD]
"""
import csv
import datetime as dt
import glob
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "sports", "pro"))
from common import path, write_json, now_utc, parse_ts, ct_date, today_ct  # noqa: E402
from results import EXTRA_LEAGUES  # noqa: E402
import ratings as R  # noqa: E402

KIND = {  # starting settings by sport type; refit them once a league has a season or two saved
    "basketball": dict(market="spread", sigma=11.5, params=dict(half_life=60, lam=6, prior_keep=0.6, hca0=3.0, lam_hca=50)),
    "football": dict(market="spread", sigma=13.5, params=dict(half_life=120, lam=8, prior_keep=0.5, hca0=2.0, lam_hca=50)),
    "hockey": dict(market="ml", sigma=2.4, params=dict(half_life=120, lam=40, prior_keep=0.5, hca0=0.25, lam_hca=300)),
    "baseball": dict(market="ml", sigma=4.4, params=dict(half_life=90, lam=60, prior_keep=0.5, hca0=0.15, lam_hca=500)),
    "soccer": dict(market="ml3", sigma=1.65, params=dict(half_life=180, lam=15, prior_keep=0.6, hca0=0.3, lam_hca=200)),
}
CALENDAR = {"wnba", "mlb", "cbase", "ufl", "mls", "nwsl", "nor1", "swe1", "bra1", "arg1", "jpn1", "libertadores"}
DAYS_AHEAD = 3


def season_of(d, lg):
    if lg in CALENDAR:
        return str(d.year)
    y = d.year if d.month >= 7 else d.year - 1
    return f"{y}-{str(y + 1)[2:]}"


def prev_season(s):
    if "-" not in s:
        return str(int(s) - 1)
    y = int(s[:4]) - 1
    return f"{y}-{str(y + 1)[2:]}"


def finals(lg):
    out, seen = [], set()
    for fn in sorted(glob.glob(path("data", "results", "2*.csv"))):
        with open(fn, newline="") as fh:
            for r in csv.DictReader(fh):
                if r["league"] != lg or str(r.get("completed")) != "True" or r["espn_id"] in seen:
                    continue
                try:
                    m = float(r["home_score"]) - float(r["away_score"])
                except (TypeError, ValueError):
                    continue
                seen.add(r["espn_id"])
                d = ct_date(r["start_utc"])
                out.append({"season": season_of(d, lg), "row": (d, r["home"], r["away"], m, str(r.get("neutral")) == "True")})
    return out


def upcoming(lg, now):
    last = {}
    for fn in sorted(glob.glob(path("odds", "espn", "*.csv"))):
        with open(fn, newline="") as fh:
            for r in csv.DictReader(fh):
                if r["league"] != lg:
                    continue
                s = parse_ts(r["start_utc"])
                if now < s <= now + dt.timedelta(days=DAYS_AHEAD) and r["first_seen_utc"] >= last.get(r["espn_id"], {}).get("first_seen_utc", ""):
                    last[r["espn_id"]] = r
    return list(last.values())


def implied(o):
    """Break-even probability of American odds; None for a missing or malformed price."""
    if o is None or abs(o) < 100:
        return None
    return -o / (-o + 100) if o < 0 else 100 / (o + 100)


def phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def price_game(kind, m, r):
    """One model-board entry for an upcoming game row from odds/espn, or None when it cannot be priced."""
    mg = R.margin(m, r["home"], r["away"])
    if mg is None:
        return None
    g = {"espnId": r["espn_id"], "start": r["start_utc"], "home": r["home"], "away": r["away"],
         "fairHomeMargin": round(mg, 2), "sigma": kind["sigma"]}
    if kind["market"] == "spread":
        hs = num(r.get("home_spread"))
        if hs is None:
            return None
        g.update(market="spread", postedHomeSpread=hs, fairHomeSpread=round(-mg, 1), edge=round(hs - (-mg), 2),
                 prob=round(phi((mg + hs) / kind["sigma"]), 4))
        return g
    ph, pa = implied(num(r.get("home_ml"))), implied(num(r.get("away_ml")))
    if ph is None or pa is None:
        return None
    if kind["market"] == "ml3":
        pd_ = implied(num(r.get("draw_ml")))
        if pd_ is None:
            return None
        tot = ph + pa + pd_
        model_h = phi((mg - 0.5) / kind["sigma"])
        g.update(market="ml3", postedHomeMl=num(r.get("home_ml")), postedAwayMl=num(r.get("away_ml")),
                 postedDrawMl=num(r.get("draw_ml")), homeProb=round(model_h, 4), noVigHomeProb=round(ph / tot, 4),
                 edge=round((model_h - ph / tot) * 100, 2))
        return g
    model_h = phi(mg / kind["sigma"])
    g.update(market="ml", postedHomeMl=num(r.get("home_ml")), postedAwayMl=num(r.get("away_ml")),
             homeProb=round(model_h, 4), noVigHomeProb=round(ph / (ph + pa), 4), edge=round((model_h - ph / (ph + pa)) * 100, 2))
    return g


def run(asof=None):
    now, asof = now_utc(), asof or today_ct()
    board, summary = [], {}
    for lg, (sport_type, slug, _) in EXTRA_LEAGUES.items():
        kind = KIND[sport_type]
        gs = finals(lg)
        if not gs:
            continue
        season = season_of(asof, lg)
        cur = [g["row"] for g in gs if g["season"] == season]
        last = [g["row"] for g in gs if g["season"] == prev_season(season)]
        prior = R.fit(last, max(x[0] for x in last) + dt.timedelta(days=1), None, **kind["params"])["r"] if last else None
        if not cur and not prior:
            continue
        m = R.fit(cur, asof, prior, **kind["params"])
        games = [x for x in (price_game(kind, m, r) for r in upcoming(lg, now)) if x]
        for x in games:
            x.update(league=lg, date=str(ct_date(x["start"])), gamesUsed=m["n"])
        board += games
        built = now.isoformat(timespec="minutes")
        write_json(path("sports", "extra", lg, "ratings_latest.json"), {
            "model": f"{lg}-ratings-v0", "asof": str(asof), "season": season, "gamesUsed": m["n"], "hca": round(m["hca"], 3),
            "prior": f"{prev_season(season)} ({len(last)} games)" if last else None,
            "ratings": sorted(({"team": t, "rating": round(v, 2)} for t, v in m["r"].items()), key=lambda x: -x["rating"])})
        st = {"lastRun": built, "model": f"{lg}-ratings-v0", "season": season, "gamesUsed": m["n"], "priorGames": len(last),
              "priced": len(games), "market": kind["market"], "role": "learning only: model-gap track in the hypothesis lab"}
        write_json(path("sports", "extra", lg, "status.json"), st)
        summary[lg] = st
    write_json(path("data", "model_board", "extra", f"{asof}.json"),
               {"model": "extra-ratings-v0", "builtAt": now.isoformat(timespec="minutes"), "games": board})
    print(f"league models: {len(summary)} leagues fitted, {len(board)} upcoming games priced")
    return summary


if __name__ == "__main__":
    run(dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else None)
