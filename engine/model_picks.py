"""Model-only picks: what the college basketball ratings model would bet, with no human or AI judgment.

Runs right after the morning odds snapshot. For every game with a DraftKings (else FanDuel) spread in the
latest snapshot and a fair line from the model: edge = posted home spread - fair home spread
(positive = the model likes the home team). Bets the model's side when |edge| >= EDGE_MIN.
Picks are committed to git before the games start, so the record is public and timestamped.

Writes:
  data/model_picks/<YYYY-MM>.json    picks, by month of the game (append only; never re-picks a game)
  data/model_board/<YYYY-MM-DD>.json  every matched game with its edge (for calibration research)
Usage: python engine/model_picks.py [--max-age-hours 3]
"""
import argparse
import datetime as dt
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (path, read_json, write_json, now_utc, parse_ts, ct_date, today_ct, match_game,  # noqa: E402
                    load_snapshot_rows, snapshot_events, pick_book_line)

MODEL_ID = "cbb-ratings-v1"
EDGE_MIN = 3.0
BOOKS = ("draftkings", "fanduel")


def all_model_picks():
    out = []
    for f in sorted(glob.glob(path("data", "model_picks", "????-??.json"))):
        out += read_json(f, [])
    return out


def main(max_age_h, now):
    fair = read_json(path("sports", "cbb", "fair_lines_latest.json"), [])
    status = read_json(path("sports", "cbb", "status.json"), {})
    if not fair:
        print("No fair lines yet; nothing to do.")
        return
    asof = status.get("asof") if isinstance(status, dict) else None
    if asof and (today_ct() - dt.date.fromisoformat(asof)).days > 2:
        print(f"Fair lines are from {asof}, more than 2 days old; skipping.")
        return
    days = [now.date() - dt.timedelta(days=i) for i in range(0, 4)]
    ev = snapshot_events(load_snapshot_rows("basketball_ncaab", days), "spreads", BOOKS)
    latest_snap = max((s[0] for e in ev.values() for s in e["snaps"]), default=None)
    if latest_snap is None or (now - latest_snap).total_seconds() > max_age_h * 3600:
        print(f"Latest college basketball snapshot is {latest_snap}; older than {max_age_h} h, skipping.")
        return
    cands = [{**g, "start": parse_ts(g["startUtc"]), "home": g["homeName"], "away": g["awayName"]}
             for g in fair if g.get("startUtc")]
    existing = {p["espnId"] for p in all_model_picks()}
    board, new = [], []
    for eid, e in ev.items():
        if e["start"] <= now + dt.timedelta(minutes=30):
            continue
        cur = pick_book_line([s for s in e["snaps"] if s[0] == latest_snap], BOOKS)
        if not cur:
            continue
        g, swapped = match_game(e["home"], e["away"], e["start"], cands)
        if not g:
            continue
        snap_t, book, outs = cur
        home_odds_name = e["away"] if swapped else e["home"]   # odds outcome name of the schedule's home team
        away_odds_name = e["home"] if swapped else e["away"]
        if home_odds_name not in outs or away_odds_name not in outs:
            continue
        hp, hprice = outs[home_odds_name]
        ap, aprice = outs[away_odds_name]
        if hp is None or ap is None:
            continue
        edge = round(hp - g["fairHomeSpread"], 1)
        first = pick_book_line(e["snaps"], BOOKS, latest=False)
        gdate = str(ct_date(g["start"]))
        row = {"date": gdate, "espnId": g["gameId"], "oddsEventId": eid, "game": f"{g['awayName']} @ {g['homeName']}",
               "neutral": g["neutral"], "postedHomeSpread": hp, "fairHomeSpread": g["fairHomeSpread"], "edge": edge,
               "book": book, "snapshotUtc": snap_t.isoformat(timespec="minutes")}
        board.append(row)
        if abs(edge) < EDGE_MIN or g["gameId"] in existing:
            continue
        home_side = edge > 0
        team = g["homeName"] if home_side else g["awayName"]
        line, odds = (hp, hprice) if home_side else (ap, aprice)
        odds_name = home_odds_name if home_side else away_odds_name
        open_line = first[2].get(odds_name, (None,))[0] if first else None
        new.append({
            "id": f"{gdate}-m-{g['gameId']}", "date": gdate, "pickDate": str(today_ct()), "sport": "cbb",
            "model": MODEL_ID, "espnId": g["gameId"], "oddsEventId": eid, "game": row["game"],
            "start": g["start"].isoformat(timespec="minutes"), "pick": f"{team} {line:+g}", "team": team,
            "side": "home" if home_side else "away", "oddsTeam": odds_name, "betType": "spread", "line": line, "odds": odds, "book": book,
            "linePickTime": snap_t.isoformat(timespec="minutes"),
            "hoursToStart": round((g["start"] - snap_t).total_seconds() / 3600, 1),
            "horizon": "same-day" if gdate == str(today_ct()) else "early-line",
            "openLine": open_line, "firstSeenUtc": first[0].isoformat(timespec="minutes") if first else None,
            "fairHomeSpread": g["fairHomeSpread"], "postedHomeSpread": hp, "edge": edge,
            "why": f"Model fair line {g['homeName']} {g['fairHomeSpread']:+g}; posted {hp:+g} ({book}); edge {abs(edge)} pts",
            "result": "pending", "final": None, "margin": None, "closeLine": None, "clv": None, "units": None,
        })
    write_json(path("data", "model_board", f"{today_ct()}.json"), {"model": MODEL_ID, "builtAt": now.isoformat(timespec="minutes"),
                                                                    "edgeMin": EDGE_MIN, "games": board})
    by_month = {}
    for p in new:
        by_month.setdefault(p["date"][:7], []).append(p)
    for m, ps in by_month.items():
        f = path("data", "model_picks", f"{m}.json")
        write_json(f, read_json(f, []) + ps)
    print(f"matched {len(board)} games with lines; {len(new)} new model picks (|edge| >= {EDGE_MIN})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-age-hours", type=float, default=3.0)
    ap.add_argument("--now", help="pretend it is this UTC time (testing)")
    a = ap.parse_args()
    main(a.max_age_hours, parse_ts(a.now) if a.now else now_utc())
