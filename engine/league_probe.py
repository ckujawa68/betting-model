"""Nightly coverage check of every league in engine/results.py: games and games with a posted line in ESPN's
free feed over the next 7 days, plus scored games saved so far. Writes data/site/league_coverage.json, which
the half-hourly line check uses to skip extra leagues with no lines (off-season, or no DraftKings numbers).
Usage: python engine/league_probe.py
"""
import csv
import datetime as dt
import glob
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, write_json, now_utc, today_ct  # noqa: E402
from results import ALL_LEAGUES, EXTRA_LEAGUES, SPORT_OF, URL, fetch  # noqa: E402
from espn_lines import parse_odds  # noqa: E402


def saved_counts():
    out = {}
    for f in glob.glob(path("data", "results", "2*.csv")):
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                if str(r.get("completed")) == "True":
                    out[r["league"]] = out.get(r["league"], 0) + 1
    return out


def run(days=7, fetcher=fetch):
    t = today_ct()
    saved = saved_counts()
    out = {}
    for lg, (a, b, x) in ALL_LEAGUES.items():
        games, odds, err = set(), set(), None
        for i in range(days):
            d = t + dt.timedelta(days=i)
            try:
                data = fetcher(URL.format(a=a, b=b, d=d.strftime("%Y%m%d"), x=x))
            except Exception as e:  # an unknown league slug or an outage: record it, keep going
                err = str(e)[:120]
                break
            for ev in (data or {}).get("events") or []:
                games.add(str(ev.get("id")))
            for g in parse_odds(lg, data):
                odds.add(g["espn_id"])
            time.sleep(0.15)
        out[lg] = {"sport": SPORT_OF[lg], "slug": f"{a}/{b}", "extra": lg in EXTRA_LEAGUES, "games7d": len(games),
                   "withOdds7d": len(odds), "finalsSaved": saved.get(lg, 0), "error": err}
    write_json(path("data", "site", "league_coverage.json"), {"asof": str(t), "builtAt": now_utc().isoformat(timespec="minutes"),
                                                             "leagues": out})
    live = [lg for lg, v in out.items() if v["withOdds7d"]]
    print(f"league probe: {len(out)} leagues, {len(live)} with lines this week; errors: "
          f"{[lg for lg, v in out.items() if v['error']] or 'none'}")
    return out


if __name__ == "__main__":
    run()
