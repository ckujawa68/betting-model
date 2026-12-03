"""Opening and closing line per game, from every feed we have.

Sources, per market (spread, total, moneyline):
  espn   hourly ESPN check (odds/espn/*.csv, DraftKings numbers): a line counts at its last trusted
         confirmation (last_seen_utc), which the hourly check stops moving while the feed is stuck
  paid   The Odds API snapshots (odds/lines/*.csv), DraftKings first, then FanDuel
The close is the latest observation taken before the start; the open is the earliest one.
Every game is keyed like the warehouse: <league>|<espn id>.

Writes data/game_lines/<YYYY-MM-DD>.csv by start date (Central), for games starting in the last
DAYS_BACK days or later. Graders read closes from here first (close_for), then fall back to snapshots.
Usage: python engine/game_lines.py [--days-back 10]
"""
import argparse
import csv
import datetime as dt
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, parse_ts, now_utc, ct_date, match_game, load_snapshot_rows  # noqa: E402

ODDS_API = {"cbb": "basketball_ncaab", "nba": "basketball_nba", "nhl": "icehockey_nhl"}
COLS = ["game_key", "league", "espn_id", "start_utc", "home", "away", "first_seen_utc", "first_seen_source",
        "open_home_spread", "open_total", "open_home_ml", "open_away_ml",
        "spread_close_source", "spread_close_utc", "close_home_spread", "close_home_spread_price", "close_away_spread_price",
        "total_close_source", "total_close_utc", "close_total", "close_over_price", "close_under_price",
        "ml_close_source", "ml_close_utc", "close_home_ml", "close_away_ml", "close_draw_ml",
        "minutes_before_start"]


def f(x):
    return float(x) if x not in (None, "", "None") else None


def i(x):
    return int(float(x)) if x not in (None, "", "None") else None


def espn_games(days_back, now):
    """{game_key: {meta..., 'obs': [observation dicts]}} from the hourly ESPN files."""
    games = {}
    cutoff = now - dt.timedelta(days=days_back + 8)
    for fn in sorted(glob.glob(path("odds", "espn", "*.csv"))):
        with open(fn, newline="") as fh:
            for r in csv.DictReader(fh):
                start = parse_ts(r["start_utc"])
                if start < cutoff:
                    continue
                k = f"{r['league']}|{r['espn_id']}"
                g = games.setdefault(k, {"game_key": k, "league": r["league"], "espn_id": r["espn_id"], "start": start,
                                         "home": r["home"], "away": r["away"], "obs": []})
                g["start"] = start   # the latest file has the latest start time
                g["obs"].append({"source": "espn", "first": parse_ts(r["first_seen_utc"]), "at": parse_ts(r["last_seen_utc"]),
                                 "home_spread": f(r["home_spread"]), "home_spread_price": i(r["home_spread_price"]),
                                 "away_spread_price": i(r["away_spread_price"]), "total": f(r["total"]),
                                 "over_price": i(r["over_price"]), "under_price": i(r["under_price"]),
                                 "home_ml": i(r["home_ml"]), "away_ml": i(r["away_ml"]), "draw_ml": i(r.get("draw_ml"))})
    return games


def result_games(days_back, now):
    games = {}
    for fn in sorted(glob.glob(path("data", "results", "*.csv"))):
        with open(fn, newline="") as fh:
            for r in csv.DictReader(fh):
                if r["league"] not in ODDS_API or not r.get("start_utc"):
                    continue
                start = parse_ts(r["start_utc"])
                if start < now - dt.timedelta(days=days_back + 1):
                    continue
                k = f"{r['league']}|{r['espn_id']}"
                games.setdefault(k, {"game_key": k, "league": r["league"], "espn_id": r["espn_id"], "start": start,
                                     "home": r["home"], "away": r["away"], "obs": []})
    return games


def paid_observations(games, days_back, now):
    """Attach paid snapshot observations to ESPN-keyed games (matched by names and start time)."""
    days = {(now - dt.timedelta(days=d)).date() for d in range(-1, days_back + 9)}
    for lg, key in ODDS_API.items():
        cands = [{"home": g["home"], "away": g["away"], "start": g["start"], "g": g} for g in games.values() if g["league"] == lg]
        by_ev = {}
        for r in load_snapshot_rows(key, days):
            if r["book"] not in ("draftkings", "fanduel"):
                continue
            by_ev.setdefault(r["event_id"], []).append(r)
        for rows in by_ev.values():
            r0 = rows[0]
            m, swapped = match_game(r0["home"], r0["away"], parse_ts(r0["commence_utc"]), cands)
            if not m:
                continue
            g = m["g"]
            home_name = r0["away"] if swapped else r0["home"]
            away_name = r0["home"] if swapped else r0["away"]
            snaps = {}
            for r in rows:
                snaps.setdefault((r["snapshot_utc"], r["book"]), {}).setdefault(r["market"], {})[r["outcome"]] = (f(r["point"]), i(r["price"]))
            for (ts, book), mk in snaps.items():
                sp, tt, h2h = mk.get("spreads", {}), mk.get("totals", {}), mk.get("h2h", {})
                g["obs"].append({"source": f"paid:{book}", "first": parse_ts(ts), "at": parse_ts(ts),
                                 "rank": 0 if book == "draftkings" else 1,
                                 "home_spread": sp.get(home_name, (None,))[0], "home_spread_price": sp.get(home_name, (None, None))[1],
                                 "away_spread_price": sp.get(away_name, (None, None))[1],
                                 "total": tt.get("Over", (None,))[0], "over_price": tt.get("Over", (None, None))[1],
                                 "under_price": tt.get("Under", (None, None))[1],
                                 "home_ml": h2h.get(home_name, (None, None))[1], "away_ml": h2h.get(away_name, (None, None))[1],
                                 "draw_ml": h2h.get("Draw", (None, None))[1]})


def pick(obs, field, start, latest=True):
    """Latest (or earliest) pregame observation that has `field`; ties go to the paid feed, DraftKings first."""
    use = [o for o in obs if o.get(field) is not None and o["at"] <= start]
    if not use:
        return None
    if latest:
        return max(use, key=lambda o: (o["at"], o["source"] != "espn", -o.get("rank", 0)))
    return min(use, key=lambda o: (o["first"], o["source"] == "espn", o.get("rank", 0)))


def build_row(g):
    s = g["start"]
    row = {"game_key": g["game_key"], "league": g["league"], "espn_id": g["espn_id"],
           "start_utc": s.isoformat(timespec="minutes"), "home": g["home"], "away": g["away"]}
    first = min(g["obs"], key=lambda o: o["first"], default=None) if g["obs"] else None
    pre = [o for o in g["obs"] if o["first"] <= s]
    if first and pre:
        first = min(pre, key=lambda o: o["first"])
        row.update({"first_seen_utc": first["first"].isoformat(timespec="minutes"), "first_seen_source": first["source"]})
    for fld, out in (("home_spread", "open_home_spread"), ("total", "open_total"), ("home_ml", "open_home_ml"), ("away_ml", "open_away_ml")):
        o = pick(g["obs"], fld, s, latest=False)
        row[out] = o[fld] if o else None
    closes = []
    for mkt, key, fields in (("spread", "home_spread", ("home_spread", "home_spread_price", "away_spread_price")),
                             ("total", "total", ("total", "over_price", "under_price")),
                             ("ml", "home_ml", ("home_ml", "away_ml", "draw_ml"))):
        o = pick(g["obs"], key, s)
        row[f"{mkt}_close_source"] = o["source"] if o else None
        row[f"{mkt}_close_utc"] = o["at"].isoformat(timespec="minutes") if o else None
        for fld in fields:
            row[f"close_{fld}"] = o[fld] if o else None
        if o:
            closes.append(o["at"])
    row["minutes_before_start"] = round((s - max(closes)).total_seconds() / 60) if closes else None
    return row


def build(days_back=10, now=None):
    now = now or now_utc()
    games = result_games(days_back, now)
    for k, g in espn_games(days_back, now).items():
        if k in games:
            games[k]["obs"] = g["obs"]
            games[k]["start"] = games[k]["start"] or g["start"]
        else:
            games[k] = g
    paid_observations(games, days_back, now)
    rows = [build_row(g) for g in games.values() if g["obs"] and g["start"] >= now - dt.timedelta(days=days_back)]
    by_day = {}
    for r in rows:
        by_day.setdefault(str(ct_date(r["start_utc"])), []).append(r)
    for day, rs in by_day.items():
        p = path("data", "game_lines", f"{day}.csv")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".tmp", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
            w.writeheader()
            for r in sorted(rs, key=lambda r: (r["league"], r["start_utc"], r["espn_id"])):
                w.writerow({k: "" if r.get(k) is None else r[k] for k in COLS})
        os.replace(p + ".tmp", p)
    return rows


# ---------- readers used by the graders ----------
def load_game_lines():
    out = {}
    for fn in sorted(glob.glob(path("data", "game_lines", "*.csv"))):
        with open(fn, newline="") as fh:
            for r in csv.DictReader(fh):
                out[r["game_key"]] = r
    return out


def close_for(lines, game_key, side, market="spread"):
    """Our side's closing number from data/game_lines: spread points from our side ('home'/'away'),
    or the total ('over'/'under'). None when unknown."""
    r = lines.get(game_key)
    if not r:
        return None
    if market == "spread":
        h = f(r.get("close_home_spread"))
        return None if h is None else (h if side == "home" else -h)
    if market == "total":
        return f(r.get("close_total"))
    return None


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days-back", type=int, default=10)
    ap.add_argument("--now")
    a = ap.parse_args()
    rows = build(a.days_back, parse_ts(a.now) if a.now else None)
    src = {}
    for r in rows:
        src[r["spread_close_source"]] = src.get(r["spread_close_source"], 0) + 1
    print(f"{len(rows)} games with lines; spread close from {src}")
