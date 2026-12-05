"""Save final scores from ESPN's public scoreboard for every league the model bets, plus the extra
learning-only leagues (EXTRA_LEAGUES).

Writes data/results/<YYYY-MM-DD>.csv (one file per scoreboard date) and rewrites it on each run, so
late finishes and postponements get corrected. Usage:
  python engine/results.py                 # yesterday and the day before (Central)
  python engine/results.py 2026-12-01 ...  # specific dates
  python engine/results.py --from 2026-10-01 --to 2026-11-30   # a range (the backfill workflow)
ONLY_LEAGUES=nba,nhl limits a run to those leagues and keeps the other leagues' rows already in each file.
"""
import csv
import datetime as dt
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, today_ct, write_json, now_utc  # noqa: E402

LEAGUES = {
    "nba": ("basketball", "nba", ""),
    "nhl": ("hockey", "nhl", ""),
    "nfl": ("football", "nfl", ""),
    "cfb": ("football", "college-football", "&groups=80"),
    "cbb": ("basketball", "mens-college-basketball", "&groups=50&limit=500"),
    "epl": ("soccer", "eng.1", ""),
    "laliga": ("soccer", "esp.1", ""),
    "seriea": ("soccer", "ita.1", ""),
    "bundesliga": ("soccer", "ger.1", ""),
    "ligue1": ("soccer", "fra.1", ""),
    "ucl": ("soccer", "uefa.champions", ""),
    "uel": ("soccer", "uefa.europa", ""),
}
# Extra leagues (added 2026-12-05): collected for learning only (lines, scores, the generic ratings models in
# engine/league_models.py and the hypothesis lab). Real picks stay on the leagues above. Leagues whose ESPN
# feed shows no posted lines are skipped by the half-hourly line check (data/site/league_coverage.json).
EXTRA_LEAGUES = {
    "wcbb": ("basketball", "womens-college-basketball", "&groups=50&limit=500"),
    "wnba": ("basketball", "wnba", ""),
    "chky": ("hockey", "mens-college-hockey", ""),
    "mlb": ("baseball", "mlb", ""),
    "cbase": ("baseball", "college-baseball", ""),
    "ufl": ("football", "ufl", ""),
    "eng2": ("soccer", "eng.2", ""), "eng3": ("soccer", "eng.3", ""), "eng4": ("soccer", "eng.4", ""),
    "engfa": ("soccer", "eng.fa", ""), "englc": ("soccer", "eng.league_cup", ""), "sco1": ("soccer", "sco.1", ""),
    "ger2": ("soccer", "ger.2", ""), "esp2": ("soccer", "esp.2", ""), "ita2": ("soccer", "ita.2", ""), "fra2": ("soccer", "fra.2", ""),
    "ned1": ("soccer", "ned.1", ""), "por1": ("soccer", "por.1", ""), "bel1": ("soccer", "bel.1", ""), "tur1": ("soccer", "tur.1", ""),
    "gre1": ("soccer", "gre.1", ""), "aut1": ("soccer", "aut.1", ""), "sui1": ("soccer", "sui.1", ""), "den1": ("soccer", "den.1", ""),
    "nor1": ("soccer", "nor.1", ""), "swe1": ("soccer", "swe.1", ""), "uecl": ("soccer", "uefa.europa.conf", ""),
    "mls": ("soccer", "usa.1", ""), "nwsl": ("soccer", "usa.nwsl", ""), "mex1": ("soccer", "mex.1", ""),
    "bra1": ("soccer", "bra.1", ""), "arg1": ("soccer", "arg.1", ""), "libertadores": ("soccer", "conmebol.libertadores", ""),
    "concacafcl": ("soccer", "concacaf.champions", ""), "jpn1": ("soccer", "jpn.1", ""), "aus1": ("soccer", "aus.1", ""),
    "ksa1": ("soccer", "ksa.1", ""),
}
ALL_LEAGUES = {**LEAGUES, **EXTRA_LEAGUES}
# league -> sport code (warehouse seed warehouse/seeds/league_sports.csv must match; a test checks it)
SPORT_OF = {lg: ("soccer" if a == "soccer" else lg) for lg, (a, b, x) in ALL_LEAGUES.items()}
URL = "https://site.api.espn.com/apis/site/v2/sports/{a}/{b}/scoreboard?dates={d}{x}"
COLS = ["league", "espn_id", "start_utc", "state", "status", "completed", "neutral",
        "home", "away", "home_score", "away_score", "espn_spread", "espn_total", "season_type"]


def fetch(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "betting-model-results/1.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:  # retry, then give up on this league
            err = e
            time.sleep(2 * (i + 1))
    raise err


def _d(x):
    """ESPN fields are sometimes null instead of missing; treat both as empty."""
    return x if isinstance(x, dict) else {}


def parse(league, data):
    out = []
    for ev in _d(data).get("events") or []:
        ev = _d(ev)
        comp = _d((ev.get("competitions") or [None])[0])
        teams = {_d(c).get("homeAway"): _d(c) for c in comp.get("competitors") or []}
        h, a = teams.get("home"), teams.get("away")
        if not h or not a:
            continue
        st = _d(_d(comp.get("status") or ev.get("status")).get("type"))
        odds = _d((comp.get("odds") or [None])[0])
        out.append({
            "league": league,
            "espn_id": ev.get("id"),
            "start_utc": ev.get("date"),
            "state": st.get("state", ""),
            "status": st.get("name", ""),
            "completed": bool(st.get("completed")),
            "neutral": bool(comp.get("neutralSite")),
            "home": _d(h.get("team")).get("displayName", ""),
            "away": _d(a.get("team")).get("displayName", ""),
            "home_score": h.get("score", "") if not isinstance(h.get("score"), dict) else _d(h.get("score")).get("value", ""),
            "away_score": a.get("score", "") if not isinstance(a.get("score"), dict) else _d(a.get("score")).get("value", ""),
            "espn_spread": odds.get("spread", ""),
            "espn_total": odds.get("overUnder", ""),
            "season_type": _d(ev.get("season")).get("type", ""),   # 1 preseason, 2 regular season, 3 postseason
        })
    return out


ONLY = [x for x in os.environ.get("ONLY_LEAGUES", "").split(",") if x]


def run(dates):
    report = {"ranAt": now_utc().isoformat(timespec="minutes"), "dates": [], "errors": []}
    for d in dates:
        rows, ok = [], 0
        p = path("data", "results", f"{d}.csv")
        if ONLY and os.path.exists(p):      # keep the leagues this run does not fetch
            with open(p, newline="") as fh:
                rows = [r for r in csv.DictReader(fh) if r["league"] not in ONLY]
        for lg, (a, b, x) in ALL_LEAGUES.items():
            if ONLY and lg not in ONLY:
                continue
            try:
                rows += parse(lg, fetch(URL.format(a=a, b=b, d=d.strftime("%Y%m%d"), x=x)))
                ok += 1
            except Exception as e:
                report["errors"].append(f"{d} {lg}: {e}")
        if ok == 0:
            report["errors"].append(f"{d}: every league failed; kept the old file")
            continue
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore", restval="")
            w.writeheader()
            w.writerows(sorted(rows, key=lambda r: (r["league"], r["start_utc"] or "", r["espn_id"] or "")))
        done = sum(1 for r in rows if r["completed"] in (True, "True"))
        report["dates"].append({"date": str(d), "games": len(rows), "final": done, "leaguesOk": ok})
        print(f"{d}: {len(rows)} games ({done} final) from {ok}/{len(ONLY or ALL_LEAGUES)} leagues")
        time.sleep(0.3)
    if not ONLY:   # a backfill must not overwrite the nightly run's report
        write_json(path("data", "results", "last_run.json"), report)
    for e in report["errors"]:
        print("ERROR", e)
    return report


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--from"]:
        a, b = dt.date.fromisoformat(args[1]), dt.date.fromisoformat(args[3])
        ds = [a + dt.timedelta(days=i) for i in range((b - a).days + 1)]
    elif args:
        ds = [dt.date.fromisoformat(a) for a in args]
    else:
        t = today_ct()
        ds = [t - dt.timedelta(days=2), t - dt.timedelta(days=1)]
    run(ds)
