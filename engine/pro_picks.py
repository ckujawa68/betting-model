"""Model-only NBA and NHL picks, right after the morning odds snapshot (champion and challenger per sport).

  nba-ratings-v1  spread: bet the model's side when |posted home spread - fair home spread| >= 3 points
  nba-blend-v1    spread: blended fair line = w x model + (1 - w) x posted; bet when its cover chance >= 53.4%
  nhl-ratings-v1  moneyline: bet the side whose model probability beats its price's break-even by 3+ points
  nhl-blend-v1    moneyline: probability blended with the market's no-vig line in log-odds (weight w);
                  bet when it beats the break-even by 1+ point
w, sigma and the early-season split come from sports/pro/params.json (experiments/pro_v1.py). Every
pick carries "prob" (its own probability of winning) so the scoreboard can score it against the market.

Writes picks into data/model_picks/<YYYY-MM>.json (same files as the college basketball models, never
re-picking a game for the same model) and every matched game to data/model_board/pro/<date>.json.
Standard library only. Usage: python engine/pro_picks.py [--max-age-hours 3] [--now ...]
"""
import argparse
import datetime as dt
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sports", "pro"))
from common import path, read_json, write_json, now_utc, parse_ts, ct_date, today_ct, implied  # noqa: E402
from common import load_snapshot_rows, snapshot_events, pick_book_line  # noqa: E402
from blend import phi, no_vig  # noqa: E402
from teams import team_id  # noqa: E402
from model_picks import all_model_picks  # noqa: E402

ODDS = {"nba": ("basketball_nba", "spreads"), "nhl": ("icehockey_nhl", "h2h")}
BOOKS = ("draftkings", "fanduel")
TAG = {"nba-ratings-v1": "na", "nba-blend-v1": "nb", "nhl-ratings-v1": "ha", "nhl-blend-v1": "hb"}
RAW_EDGE_PTS, BLEND_MIN_COVER, NHL_RAW_EV, NHL_BLEND_EV = 3.0, 0.534, 0.03, 0.01


def logit(p):
    p = min(1 - 1e-6, max(1e-6, p))
    return math.log(p / (1 - p))


def sigmoid(x):
    return 1 / (1 + math.exp(-x))


def blend_prob(p, q, w):
    return sigmoid(w * logit(p) + (1 - w) * logit(q))


def weight(P, sport, d):
    return P[sport]["weightEarly"] if d.month in P[sport].get("earlyMonths", [10, 11, 12]) else P[sport]["weightLate"]


def nba_views(posted_home, home_price, away_price, fair_home, sigma, w):
    """{model: {side, prob, edge, bet}} for one NBA game at the posted spread."""
    raw = round(posted_home - fair_home, 1)
    b = round(w * raw, 2)
    side = lambda e: "home" if e > 0 else "away" if e < 0 else None  # noqa: E731
    return {"nba-ratings-v1": {"side": side(raw), "edge": raw, "prob": round(phi(abs(raw) / sigma), 4), "bet": abs(raw) >= RAW_EDGE_PTS},
            "nba-blend-v1": {"side": side(b), "edge": b, "prob": round(phi(abs(b) / sigma), 4),
                             "bet": b != 0 and phi(abs(b) / sigma) >= BLEND_MIN_COVER}}


def nhl_views(p_home, home_price, away_price, w):
    """{model: {side, prob, edge (probability over break-even), bet}} for one NHL game on the moneyline."""
    q = no_vig(home_price, away_price)
    out = {}
    for mid, p, thr in (("nhl-ratings-v1", p_home, NHL_RAW_EV), ("nhl-blend-v1", blend_prob(p_home, q, w), NHL_BLEND_EV)):
        eh, ea = p - implied(home_price), (1 - p) - implied(away_price)
        home = eh >= ea
        out[mid] = {"side": "home" if home else "away", "prob": round(p if home else 1 - p, 4),
                    "edge": round(max(eh, ea), 4), "bet": max(eh, ea) >= thr, "pHome": round(p, 4)}
    out["market"] = {"qHome": round(q, 4)}
    return out


def main(max_age_h, now):
    P = read_json(path("sports", "pro", "params.json"))
    existing = {(p.get("model"), str(p["espnId"])) for p in all_model_picks()}
    new, board_all = [], []
    for sport, (key, market) in ODDS.items():
        fair = read_json(path("sports", sport, "fair_lines_latest.json"), []) or []
        if not fair:
            print(f"{sport}: no fair lines")
            continue
        days = [now.date() - dt.timedelta(days=i) for i in range(0, 3)]
        ev = snapshot_events(load_snapshot_rows(key, days), market, BOOKS)
        latest = max((s[0] for e in ev.values() for s in e["snaps"]), default=None)
        if latest is None or (now - latest).total_seconds() > max_age_h * 3600:
            print(f"{sport}: latest snapshot {latest} is older than {max_age_h} h; skipping")
            continue
        by_teams = {}
        for g in fair:
            by_teams.setdefault((g["home"], g["away"]), []).append(g)
        for eid, e in ev.items():
            if e["start"] <= now + dt.timedelta(minutes=30):
                continue
            h, a = team_id(sport, e["home"]), team_id(sport, e["away"])
            cands = [g for g in by_teams.get((h, a), []) if abs((parse_ts(g["startUtc"]) - e["start"]).total_seconds()) < 6 * 3600]
            if len(cands) != 1:
                continue
            g = cands[0]
            cur = pick_book_line([s for s in e["snaps"] if s[0] == latest], BOOKS)
            if not cur or e["home"] not in cur[2] or e["away"] not in cur[2]:
                continue
            snap_t, book, outs = cur
            (hp, hpr), (ap, apr) = outs[e["home"]], outs[e["away"]]
            d = ct_date(g["startUtc"])
            w = weight(P, sport, d)
            first = pick_book_line(e["snaps"], BOOKS, latest=False)
            row = {"sport": sport, "date": str(d), "espnId": g["gameId"], "oddsEventId": eid, "start": g["startUtc"],
                   "game": f"{g['awayName']} @ {g['homeName']}", "book": book, "snapshotUtc": snap_t.isoformat(timespec="minutes"),
                   "homePrice": hpr, "awayPrice": apr, "weight": w}
            if sport == "nba":
                if hp is None:
                    continue
                views = nba_views(hp, hpr, apr, g["fairHomeSpread"], P["nba"]["sigma"], w)
                row.update({"betType": "spread", "postedHomeSpread": hp, "fairHomeSpread": g["fairHomeSpread"],
                            "sigma": P["nba"]["sigma"], "rawEdge": views["nba-ratings-v1"]["edge"],
                            "blendEdge": views["nba-blend-v1"]["edge"], "qHomeCover": round(no_vig(hpr, apr), 4)})
            else:
                views = nhl_views(g["homeWinProb"], hpr, apr, w)
                row.update({"betType": "moneyline", "pHomeModel": views["nhl-ratings-v1"]["pHome"],
                            "pHomeBlend": views["nhl-blend-v1"]["pHome"], "qHome": views["market"]["qHome"]})
            board_all.append(row)
            for mid, v in views.items():
                if mid == "market" or not v["bet"] or (mid, str(g["gameId"])) in existing:
                    continue
                home = v["side"] == "home"
                team = g["homeName"] if home else g["awayName"]
                odds_name = e["home"] if home else e["away"]
                line = (hp if home else ap) if sport == "nba" else None
                odds, opp = (hpr, apr) if home else (apr, hpr)
                open_ = first[2].get(odds_name, (None, None)) if first else (None, None)
                gdate = str(d)
                pick = f"{team} {line:+g}" if line is not None else f"{team} ML {odds:+d}"
                why = (f"{mid}: fair home spread {g['fairHomeSpread']:+g}, posted {hp:+g}; edge {abs(v['edge'])} pts, cover {v['prob']:.1%}"
                       if sport == "nba" else
                       f"{mid}: {team} {v['prob']:.1%} vs break-even {implied(odds):.1%} at {odds:+d} (no-vig home {views['market']['qHome']:.1%})")
                new.append({
                    "id": f"{gdate}-{TAG[mid]}-{g['gameId']}", "date": gdate, "pickDate": str(today_ct()), "sport": sport,
                    "model": mid, "espnId": str(g["gameId"]), "oddsEventId": eid, "game": row["game"], "start": g["startUtc"],
                    "pick": pick, "team": team, "side": v["side"], "oddsTeam": odds_name, "betType": row["betType"],
                    "line": line, "odds": odds, "oppOdds": opp, "book": book, "linePickTime": snap_t.isoformat(timespec="minutes"),
                    "hoursToStart": round((parse_ts(g["startUtc"]) - snap_t).total_seconds() / 3600, 1),
                    "horizon": "same-day" if gdate == str(today_ct()) else "early-line",
                    "openLine": open_[0] if sport == "nba" else open_[1],
                    "firstSeenUtc": first[0].isoformat(timespec="minutes") if first else None,
                    "fairHomeSpread": g.get("fairHomeSpread"), "postedHomeSpread": hp if sport == "nba" else None,
                    "edge": v["edge"], "prob": v["prob"], "why": why,
                    "result": "pending", "final": None, "margin": None, "closeLine": None, "clv": None, "units": None})
                existing.add((mid, str(g["gameId"])))
    write_json(path("data", "model_board", "pro", f"{today_ct()}.json"),
               {"builtAt": now.isoformat(timespec="minutes"), "params": {k: P[k] for k in ("nba", "nhl")}, "games": board_all})
    by_month = {}
    for p in new:
        by_month.setdefault(p["date"][:7], []).append(p)
    for m, ps in by_month.items():
        f = path("data", "model_picks", f"{m}.json")
        write_json(f, (read_json(f, []) or []) + ps)
    counts = {}
    for p in new:
        counts[p["model"]] = counts.get(p["model"], 0) + 1
    print(f"board: {len(board_all)} games; new picks: {counts or 'none'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-age-hours", type=float, default=3.0)
    ap.add_argument("--now")
    a = ap.parse_args()
    main(a.max_age_hours, parse_ts(a.now) if a.now else now_utc())
