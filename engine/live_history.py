"""Pattern Lab files from our own feed: every finished game since we started collecting (data/results) joined
to its opening and closing line (data/game_lines), one file per sport in the history format, plus the opening
numbers (ospr, otot, omlh, omla) the old history files lack.

Writes data/history/live/<sport>.json for the six main sports and the extra leagues (engine/results.py), and
data/history/live/index.json (games per sport, first and last day). Run nightly after game_lines.
Usage: python engine/live_history.py
"""
import csv
import datetime as dt
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, write_json, now_utc  # noqa: E402
from results import ALL_LEAGUES, SPORT_OF  # noqa: E402

LABELS = {"cbb": "College basketball", "nba": "NBA", "nhl": "NHL", "nfl": "NFL", "cfb": "College football", "soccer": "Soccer",
          "wcbb": "Women's college basketball", "wnba": "WNBA", "chky": "College hockey", "mlb": "MLB",
          "cbase": "College baseball", "ufl": "UFL"}
LEAGUE_NAMES = {
    "epl": "Premier League", "laliga": "La Liga", "seriea": "Serie A", "bundesliga": "Bundesliga", "ligue1": "Ligue 1",
    "ucl": "Champions League", "uel": "Europa League", "uecl": "Conference League", "eng2": "Championship",
    "eng3": "League One", "eng4": "League Two", "engfa": "FA Cup", "englc": "League Cup", "sco1": "Scottish Premiership",
    "ger2": "2. Bundesliga", "esp2": "Segunda Division", "ita2": "Serie B", "fra2": "Ligue 2", "ned1": "Eredivisie",
    "por1": "Primeira Liga", "bel1": "Belgian Pro League", "tur1": "Super Lig", "gre1": "Greek Super League",
    "aut1": "Austrian Bundesliga", "sui1": "Swiss Super League", "den1": "Danish Superliga", "nor1": "Eliteserien",
    "swe1": "Allsvenskan", "mls": "MLS", "nwsl": "NWSL", "mex1": "Liga MX", "bra1": "Brasileirao", "arg1": "Argentina Primera",
    "libertadores": "Copa Libertadores", "concacafcl": "CONCACAF Champions Cup", "jpn1": "J1 League", "aus1": "A-League",
    "ksa1": "Saudi Pro League"}
CALENDAR = {"wnba", "mlb", "cbase", "ufl", "mls", "nwsl", "nor1", "swe1", "bra1", "arg1", "jpn1", "libertadores"}


def num(x):
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def season_of(d, lg, sport):
    if lg in CALENDAR:
        return str(d.year)
    if sport in ("nfl", "cfb"):
        return str(d.year if d.month >= 3 else d.year - 1)
    y = d.year if d.month >= 7 else d.year - 1
    return f"{y}-{str(y + 1)[2:]}"


def build():
    lines = {}
    for f in sorted(glob.glob(path("data", "game_lines", "2*.csv"))):
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                lines[(r["league"], str(r["espn_id"]))] = r
    games = {}
    for f in sorted(glob.glob(path("data", "results", "2*.csv"))):
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                if str(r.get("completed")) != "True" or r["league"] not in ALL_LEAGUES:
                    continue
                hs, as_ = num(r.get("home_score")), num(r.get("away_score"))
                if hs is None or as_ is None:
                    continue
                games[(r["league"], str(r["espn_id"]))] = (r, hs, as_)
    by_sport = {}
    for key, (r, hs, as_) in games.items():
        ln = lines.get(key)
        if not ln:
            continue
        close = [num(ln.get(k)) for k in ("close_home_spread", "close_total", "close_home_ml")]
        if all(v is None for v in close):
            continue
        lg, sport = key[0], SPORT_OF[key[0]]
        start = dt.datetime.fromisoformat(r["start_utc"].replace("Z", "+00:00"))
        d = (start - dt.timedelta(hours=6)).date()          # Central-ish game day
        by_sport.setdefault(sport, []).append(dict(
            d=d, lg=LEAGUE_NAMES.get(lg, lg) if sport == "soccer" else LABELS[sport], season=season_of(d, lg, sport),
            h=r["home"], a=r["away"], hs=hs, as_=as_, neu=1 if str(r.get("neutral")) == "True" else 0,
            po=1 if str(r.get("season_type")) == "3" else 0,
            spr=num(ln.get("close_home_spread")), sph=num(ln.get("close_home_spread_price")), spa=num(ln.get("close_away_spread_price")),
            tot=num(ln.get("close_total")), op=num(ln.get("close_over_price")), up=num(ln.get("close_under_price")),
            mlh=num(ln.get("close_home_ml")), mla=num(ln.get("close_away_ml")), mld=num(ln.get("close_draw_ml")),
            ospr=num(ln.get("open_home_spread")), otot=num(ln.get("open_total")),
            omlh=num(ln.get("open_home_ml")), omla=num(ln.get("open_away_ml")), cmin=num(ln.get("minutes_before_start"))))
    index = {}
    os.makedirs(path("data", "history", "live"), exist_ok=True)
    for sport, rows in by_sport.items():
        rows.sort(key=lambda x: (x["d"], x["h"]))
        t0 = rows[0]["d"]
        teams = sorted({x["h"] for x in rows} | {x["a"] for x in rows})
        seasons = sorted({x["season"] for x in rows})
        leagues = sorted({x["lg"] for x in rows})
        ti, si, li = ({v: i for i, v in enumerate(z)} for z in (teams, seasons, leagues))
        last = {}
        rh, ra = [], []
        for x in rows:                                   # days since each team's previous game (1 = played yesterday)
            for team, out in ((x["h"], rh), (x["a"], ra)):
                p = last.get(team)
                out.append(min((x["d"] - p).days, 10) if p else None)
                last[team] = x["d"]
        col = lambda k: [x[k] for x in rows]  # noqa: E731
        data = {
            "sport": sport, "label": LABELS[sport], "source": "live",
            "about": f"Our own feed: ESPN finals joined to the opening and closing DraftKings line we saved, since {t0}.",
            "t0": str(t0), "n": len(rows), "teams": teams, "leagues": leagues, "seasons": seasons,
            "cols": {"day": [(x["d"] - t0).days for x in rows], "se": [si[x["season"]] for x in rows],
                     "lg": [li[x["lg"]] for x in rows], "h": [ti[x["h"]] for x in rows], "a": [ti[x["a"]] for x in rows],
                     "hs": col("hs"), "as": col("as_"), "neu": col("neu"), "po": col("po"), "spr": col("spr"), "sph": col("sph"),
                     "spa": col("spa"), "tot": col("tot"), "op": col("op"), "up": col("up"), "mlh": col("mlh"), "mla": col("mla"),
                     "mld": col("mld"), "rh": rh, "ra": ra, "ospr": col("ospr"), "otot": col("otot"), "omlh": col("omlh"),
                     "omla": col("omla"), "cmin": col("cmin")}}
        write_json(path("data", "history", "live", f"{sport}.json"), data)
        index[sport] = {"label": LABELS[sport], "games": len(rows), "first": str(t0), "last": str(rows[-1]["d"]),
                        "leagues": len(leagues), "withOpen": sum(1 for x in rows if x["ospr"] is not None or x["omlh"] is not None)}
    write_json(path("data", "history", "live", "index.json"), {"builtAt": now_utc().isoformat(timespec="minutes"), "sports": index})
    print("live history:", {k: v["games"] for k, v in index.items()})
    return index


if __name__ == "__main__":
    build()
