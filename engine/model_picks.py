"""Model-only picks: what the college basketball models would bet, with no human or AI judgment.

Runs right after the morning odds snapshot. For every game with a DraftKings (else FanDuel) spread in the
latest snapshot and a fair line from the model: edge = posted home spread - fair home spread
(positive = the model likes the home team). Bets the model's side when |edge| >= EDGE_MIN.
Picks are committed to git before the games start, so the record is public and timestamped.

Two models run side by side (champion / challenger):
  cbb-ratings-v1  the ratings model on its own: bets when |edge| >= EDGE_MIN points.
  cbb-blend-v1    the market-blended challenger (sports/cbb/blend_params.json): fair line =
                  w * model + (1 - w) * posted line, so its edge is w * the raw edge; bets when its
                  cover probability Phi(blended edge / sigma) >= betMinProb.
Every pick carries "prob", the model's own probability that its side covers, so the scoreboard
(engine/scoreboard.py) can score it by log loss against the market.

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
from blend import cover_prob, blend_fair  # noqa: E402

MODEL_ID = "cbb-ratings-v1"
BLEND_ID = "cbb-blend-v1"
EDGE_MIN = 3.0
BOOKS = ("draftkings", "fanduel")
DEFAULT_BLEND = {"weightEarly": 0.08, "weightLate": 0.025, "sigmaEarly": 11.5, "sigmaLate": 10.9, "betMinProb": 0.534}


def blend_params():
    return {**DEFAULT_BLEND, **(read_json(path("sports", "cbb", "blend_params.json"), {}) or {})}


def is_early(game_date):
    """July-December: the model is still learning the new season, so the blend gives it more weight."""
    return game_date.month >= 7


def evaluate(posted_home, fair_home, early, bp):
    """Both models' view of one game. Edges are in points from the home side (+ = likes home).
    Returns {model_id: {"edge", "fair", "prob" (P(its side covers)), "bet" (bool), "side"}}."""
    raw = round(posted_home - fair_home, 1)
    sig = bp["sigmaEarly"] if early else bp["sigmaLate"]
    w = bp["weightEarly"] if early else bp["weightLate"]
    b_fair = blend_fair(fair_home, posted_home, w)
    b_edge = round(posted_home - b_fair, 2)
    p_raw, p_blend = cover_prob(abs(raw), sig), cover_prob(abs(b_edge), sig)
    side = lambda e: "home" if e > 0 else "away" if e < 0 else None  # noqa: E731
    return {
        MODEL_ID: {"edge": raw, "fair": fair_home, "prob": round(p_raw, 4), "side": side(raw), "bet": abs(raw) >= EDGE_MIN},
        BLEND_ID: {"edge": b_edge, "fair": b_fair, "prob": round(p_blend, 4), "side": side(b_edge), "weight": w, "sigma": sig,
                   "bet": b_edge != 0 and p_blend >= bp["betMinProb"]},
    }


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
    existing = {(p.get("model", MODEL_ID), p["espnId"]) for p in all_model_picks()}
    bp = blend_params()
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
        first = pick_book_line(e["snaps"], BOOKS, latest=False)
        gdate = str(ct_date(g["start"]))
        views = evaluate(hp, g["fairHomeSpread"], is_early(ct_date(g["start"])), bp)
        raw, bl = views[MODEL_ID], views[BLEND_ID]
        row = {"date": gdate, "espnId": g["gameId"], "oddsEventId": eid, "game": f"{g['awayName']} @ {g['homeName']}",
               "neutral": g["neutral"], "postedHomeSpread": hp, "homeOddsName": home_odds_name, "homePrice": hprice, "awayPrice": aprice,
               "fairHomeSpread": g["fairHomeSpread"], "edge": raw["edge"], "prob": raw["prob"],
               "blendFairHomeSpread": bl["fair"], "blendEdge": bl["edge"], "blendProb": bl["prob"], "blendWeight": bl["weight"],
               "sigma": bl["sigma"], "start": g["start"].isoformat(timespec="minutes"),
               "book": book, "snapshotUtc": snap_t.isoformat(timespec="minutes")}
        board.append(row)
        for mid, v in views.items():
            if not v["bet"] or (mid, g["gameId"]) in existing:
                continue
            home_side = v["side"] == "home"
            team = g["homeName"] if home_side else g["awayName"]
            line, odds = (hp, hprice) if home_side else (ap, aprice)
            odds_name = home_odds_name if home_side else away_odds_name
            open_line = first[2].get(odds_name, (None,))[0] if first else None
            tag = "m" if mid == MODEL_ID else "b"
            if mid == MODEL_ID:
                why = f"Model fair line {g['homeName']} {g['fairHomeSpread']:+g}; posted {hp:+g} ({book}); edge {abs(v['edge'])} pts"
            else:
                why = (f"Blend {v['weight']:g} x model {g['fairHomeSpread']:+g} + {1 - v['weight']:g} x posted {hp:+g} = "
                       f"{g['homeName']} {v['fair']:+g}; edge {abs(v['edge'])} pts, cover {v['prob']:.1%}")
            new.append({
                "id": f"{gdate}-{tag}-{g['gameId']}", "date": gdate, "pickDate": str(today_ct()), "sport": "cbb",
                "model": mid, "espnId": g["gameId"], "oddsEventId": eid, "game": row["game"],
                "start": g["start"].isoformat(timespec="minutes"), "pick": f"{team} {line:+g}", "team": team,
                "side": v["side"], "oddsTeam": odds_name, "betType": "spread", "line": line, "odds": odds, "book": book,
                "oppOdds": aprice if home_side else hprice,
                "linePickTime": snap_t.isoformat(timespec="minutes"),
                "hoursToStart": round((g["start"] - snap_t).total_seconds() / 3600, 1),
                "horizon": "same-day" if gdate == str(today_ct()) else "early-line",
                "openLine": open_line, "firstSeenUtc": first[0].isoformat(timespec="minutes") if first else None,
                "fairHomeSpread": v["fair"], "modelFairHomeSpread": g["fairHomeSpread"], "postedHomeSpread": hp,
                "edge": v["edge"], "rawEdge": raw["edge"], "prob": v["prob"],
                "why": why,
                "result": "pending", "final": None, "margin": None, "closeLine": None, "clv": None, "units": None,
            })
            existing.add((mid, g["gameId"]))
    write_json(path("data", "model_board", f"{today_ct()}.json"), {"model": MODEL_ID, "challenger": BLEND_ID, "builtAt": now.isoformat(timespec="minutes"),
                                                                    "edgeMin": EDGE_MIN, "blend": bp, "games": board})
    by_month = {}
    for p in new:
        by_month.setdefault(p["date"][:7], []).append(p)
    for m, ps in by_month.items():
        f = path("data", "model_picks", f"{m}.json")
        write_json(f, read_json(f, []) + ps)
    n_raw = sum(p["model"] == MODEL_ID for p in new)
    print(f"matched {len(board)} games with lines; new picks: {n_raw} {MODEL_ID} (|edge| >= {EDGE_MIN}), "
          f"{len(new) - n_raw} {BLEND_ID} (cover >= {bp['betMinProb']:.1%})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-age-hours", type=float, default=3.0)
    ap.add_argument("--now", help="pretend it is this UTC time (testing)")
    a = ap.parse_args()
    main(a.max_age_hours, parse_ts(a.now) if a.now else now_utc())
