"""Nightly NBA and NHL ratings: fit on this season's games, write fair lines for upcoming games.

Games: data/results/*.csv (ESPN finals; preseason dropped when the file says so). Starting ratings:
last season's final ratings, from data/history when it has that season, otherwise fitted from last
season's games in data/results. Settings, sigma and blend weights: sports/pro/params.json
(experiments/pro_v1.py). Upcoming games and their ESPN ids: the hourly ESPN check (odds/espn/).

Writes, per sport (nba, nhl):
  sports/<sport>/fair_lines_latest.json   [{gameId, date, startUtc, homeName, awayName, home, away,
                                           fairHomeMargin, fairHomeSpread (NBA), homeWinProb, sigma}]
  sports/<sport>/fair_lines/<date>.json, ratings_latest.json, status.json
Usage: python engine/pro_models.py [asof YYYY-MM-DD]
"""
import csv
import datetime as dt
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "sports", "pro"))
from common import path, read_json, write_json, now_utc, parse_ts, ct_date, today_ct  # noqa: E402
import ratings as R  # noqa: E402
from teams import team_id, HISTORY_ALIAS  # noqa: E402

DAYS_AHEAD = 3


def season_of(d, sport):
    """'2026-27' for a game on 2026-11-30 (both leagues start in the fall)."""
    y = d.year if d.month >= 8 else d.year - 1
    return f"{y}-{str(y + 1)[2:]}"


def result_games(sport):
    out, seen = [], set()
    for fn in sorted(glob.glob(path("data", "results", "*.csv"))):
        with open(fn, newline="") as fh:
            for r in csv.DictReader(fh):
                if r["league"] != sport or r.get("completed") not in ("True", True) or r.get("home_score") in ("", None):
                    continue
                if str(r.get("season_type", "")) == "1" or r["espn_id"] in seen:     # preseason, duplicates
                    continue
                h, a = team_id(sport, r["home"]), team_id(sport, r["away"])
                if not h or not a:            # exhibition opponents outside the league
                    continue
                seen.add(r["espn_id"])
                d = ct_date(r["start_utc"])
                out.append({"season": season_of(d, sport), "date": d, "home": h, "away": a,
                            "margin": int(float(r["home_score"])) - int(float(r["away_score"])),
                            "neutral": r.get("neutral") in ("True", True)})
    return out


def history_games(sport, season):
    d = read_json(path("data", "history", f"{sport}.json"), None)
    if not d or season not in d["seasons"]:
        return []
    c, teams, si = d["cols"], d["teams"], d["seasons"].index(season)
    t0 = dt.date.fromisoformat(d["t0"])
    alias = HISTORY_ALIAS[sport]
    return [{"season": season, "date": t0 + dt.timedelta(days=c["day"][k]), "home": alias.get(teams[c["h"][k]], teams[c["h"][k]]),
             "away": alias.get(teams[c["a"][k]], teams[c["a"][k]]), "margin": c["hs"][k] - c["as"][k], "neutral": bool(c["neu"][k])}
            for k in range(d["n"]) if c["se"][k] == si]


def rows(gs):
    return [(g["date"], g["home"], g["away"], g["margin"], g["neutral"]) for g in gs]


def prior_for(sport, season, params, allres):
    """Final ratings of the season before `season` (and that season's own prior, one level back)."""
    def prev(s):
        y = int(s[:4]) - 1
        return f"{y}-{str(y + 1)[2:]}"
    p1, p2 = prev(season), prev(prev(season))
    g2 = history_games(sport, p2) or [g for g in allres if g["season"] == p2]
    g1 = history_games(sport, p1) or [g for g in allres if g["season"] == p1]
    if not g1:
        return None, None
    pr2 = R.fit(rows(g2), max(g["date"] for g in g2) + dt.timedelta(days=1), None, **params)["r"] if g2 else None
    m1 = R.fit(rows(g1), max(g["date"] for g in g1) + dt.timedelta(days=1), pr2, **params)
    return m1["r"], f"{p1} ({'history' if history_games(sport, p1) else 'results'}, {len(g1)} games)"


def upcoming(sport, now):
    """Upcoming games from the hourly ESPN files: latest row per game, starting within DAYS_AHEAD days."""
    games = {}
    for fn in sorted(glob.glob(path("odds", "espn", "*.csv"))):
        with open(fn, newline="") as fh:
            for r in csv.DictReader(fh):
                if r["league"] != sport:
                    continue
                s = parse_ts(r["start_utc"])
                if now < s <= now + dt.timedelta(days=DAYS_AHEAD):
                    games[r["espn_id"]] = {"gameId": r["espn_id"], "startUtc": r["start_utc"], "homeName": r["home"], "awayName": r["away"]}
    return list(games.values())


def run(sport, asof, now, P):
    params = P[sport]["params"]
    sigma = P[sport]["sigma"]
    allres = result_games(sport)
    season = season_of(asof, sport)
    cur = [g for g in allres if g["season"] == season]
    prior, prior_src = prior_for(sport, season, params, allres)
    m = R.fit(rows(cur), asof, prior, **params)
    fair = []
    for u in upcoming(sport, now):
        h, a = team_id(sport, u["homeName"]), team_id(sport, u["awayName"])
        mg = R.margin(m, h, a) if h and a else None
        if mg is None:
            continue
        fair.append({**u, "date": str(ct_date(u["startUtc"])), "home": h, "away": a, "fairHomeMargin": round(mg, 2),
                     "fairHomeSpread": round(-mg, 1) if sport == "nba" else None,
                     "homeWinProb": round(R.p_home_win(mg, sigma), 4), "sigma": sigma})
    fair.sort(key=lambda g: g["startUtc"])
    model_id = P[sport]["model"]
    built = now.isoformat(timespec="minutes")
    write_json(path("sports", sport, "fair_lines", f"{asof}.json"), {"model": model_id, "asof": str(asof), "builtAt": built, "fair": fair})
    write_json(path("sports", sport, "fair_lines_latest.json"), fair)
    write_json(path("sports", sport, "ratings_latest.json"), {
        "model": model_id, "asof": str(asof), "season": season, "gamesUsed": m["n"], "hca": round(m["hca"], 3),
        "prior": prior_src, "ratings": sorted(({"team": t, "rating": round(v, 2)} for t, v in m["r"].items()), key=lambda x: -x["rating"])})
    status = {"lastRun": built, "ok": m["n"] > 0 or prior is not None, "model": model_id, "asof": str(asof), "season": season,
              "gamesUsed": m["n"], "prior": prior_src, "fairLines": len(fair),
              "role": "model-only practice track and scoreboard entry; not a real-pick trigger"}
    write_json(path("sports", sport, "status.json"), status)
    print(f"{sport}: season {season}, {m['n']} games, prior {prior_src}, hca {m['hca']:.2f}, {len(fair)} fair lines")
    return status


def main(asof=None):
    now = now_utc()
    asof = asof or today_ct()
    P = read_json(path("sports", "pro", "params.json"))
    for sport in ("nba", "nhl"):
        run(sport, asof, now, P)


if __name__ == "__main__":
    main(dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else None)
