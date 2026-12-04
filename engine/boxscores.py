"""Save player box scores from ESPN game summaries so the props tracker can be graded.

The picks run cannot reach ESPN's summary endpoint reliably (its web fetch gets stale cached copies),
so the nightly engine saves the numbers here instead. For each completed game in
data/results/<date>.csv of the leagues below, writes data/boxscores/<date>.csv: one row per player with
league, espn_id, team, athlete_id, name, dnp, and the common prop stats (points, rebounds, assists,
threes, steals, blocks for basketball; goals, assists, points, shots, saves for hockey), plus every
raw ESPN label in stats_json. Usage:
  python engine/boxscores.py                 # yesterday and the day before (Central)
  python engine/boxscores.py 2026-12-03 ...  # specific dates
"""
import csv
import datetime as dt
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, today_ct  # noqa: E402
from results import fetch, _d  # noqa: E402

LEAGUES = {"nba": ("basketball", "nba"), "nhl": ("hockey", "nhl"), "cbb": ("basketball", "mens-college-basketball")}
URL = "https://site.api.espn.com/apis/site/v2/sports/{a}/{b}/summary?event={e}"
COLS = ["league", "espn_id", "team", "athlete_id", "name", "dnp", "minutes",
        "points", "rebounds", "assists", "threes", "steals", "blocks", "goals", "shots", "saves", "stats_json"]


def _num(v):
    try:
        return float(str(v).split("-")[0]) if v not in (None, "", "--") else None
    except ValueError:
        return None


def parse_summary(league, espn_id, data):
    """One dict per player. ESPN groups players by team, then by stat block (labels + per-athlete stats)."""
    out = {}
    for team in _d(_d(data).get("boxscore")).get("players") or []:
        tname = _d(_d(team).get("team")).get("displayName", "")
        for block in _d(team).get("statistics") or []:
            labels = [str(x).upper() for x in (_d(block).get("labels") or [])]
            for a in _d(block).get("athletes") or []:
                a = _d(a)
                ath = _d(a.get("athlete"))
                aid = str(ath.get("id", ""))
                if not aid:
                    continue
                row = out.setdefault(aid, {"league": league, "espn_id": str(espn_id), "team": tname, "athlete_id": aid,
                                           "name": ath.get("displayName", ""), "dnp": bool(a.get("didNotPlay")), "_raw": {}})
                row["dnp"] = row["dnp"] and bool(a.get("didNotPlay"))
                for lab, val in zip(labels, a.get("stats") or []):
                    row["_raw"][lab] = val
    rows = []
    for row in out.values():
        r = row.pop("_raw")
        if league in ("nba", "cbb"):
            row.update(minutes=_num(r.get("MIN")), points=_num(r.get("PTS")), rebounds=_num(r.get("REB")),
                       assists=_num(r.get("AST")), threes=_num(r.get("3PT")), steals=_num(r.get("STL")), blocks=_num(r.get("BLK")))
        else:
            g, a_ = _num(r.get("G")), _num(r.get("A"))
            row.update(minutes=r.get("TOI"), goals=g, assists=a_,
                       points=(g or 0) + (a_ or 0) if (g is not None or a_ is not None) else None,
                       shots=_num(r.get("S") if "S" in r else r.get("SOG")), saves=_num(r.get("SV")))
        if all(row.get(k) is None for k in ("minutes", "points", "rebounds", "assists", "goals", "saves")):
            row["dnp"] = True
        row["stats_json"] = json.dumps(r, separators=(",", ":"))
        rows.append(row)
    return rows


def run(dates, leagues=("nba", "nhl")):
    errors = []
    for d in dates:
        res = path("data", "results", f"{d}.csv")
        if not os.path.exists(res):
            continue
        with open(res, newline="") as fh:
            games = [g for g in csv.DictReader(fh) if g["league"] in leagues and g["completed"] in ("True", True)]
        rows = []
        for g in games:
            a, b = LEAGUES[g["league"]]
            try:
                rows += parse_summary(g["league"], g["espn_id"], fetch(URL.format(a=a, b=b, e=g["espn_id"])))
            except Exception as e:
                errors.append(f"{d} {g['league']} {g['espn_id']}: {e}")
            time.sleep(0.3)
        if not rows:
            continue
        p = path("data", "boxscores", f"{d}.csv")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore", restval="")
            w.writeheader()
            w.writerows(sorted(rows, key=lambda r: (r["league"], r["espn_id"], r["team"], r["name"])))
        print(f"{d}: {len(rows)} player rows from {len(games)} games")
    for e in errors:
        print("ERROR", e)
    return errors


if __name__ == "__main__":
    args = sys.argv[1:]
    t = today_ct()
    run([dt.date.fromisoformat(a) for a in args] if args else [t - dt.timedelta(days=2), t - dt.timedelta(days=1)])
