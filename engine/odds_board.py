"""Odds board, market lean and the lean + model test (hypothesis H13).

  python engine/odds_board.py           build data/site/odds_board.json from the latest paid snapshot of each sport
                                        (every book's line and price per game, the best price on the owner's four
                                        apps, Pinnacle's fair line, the market lean and how the line moved today),
                                        and log the lean + model rows for H13 (morning snapshots only)
  python engine/odds_board.py --grade   grade the H13 log: data/site/lean_model_record.json

MARKET LEAN: Pinnacle (the sharpest book) usually moves first. The lean is the gap between Pinnacle's fair line
(the number where each side is a 50/50 bet once its margin is removed) and the line on the owner's apps: Pinnacle
fair home -5.2 while DraftKings deals home -4.5 means the sharp market leans home by 0.7 points, and home -4.5 is the
value side at DraftKings. Moneylines use no-vig win probability instead of points.

H13 (lean + model): when the market lean and one of our own models (college basketball ratings, NBA and NHL fair
lines) point the same way, does the bet beat the closing line and win more than either signal alone? Each morning,
every game whose DraftKings line is at least 0.5 points (spreads, totals) or 1.5 percentage points (moneylines) off
Pinnacle's fair line is logged once, with the model's view; the record compares "agree", "disagree" and "no model
view" by closing-line value and return. It is a test only: nothing here changes a pick.
"""
import csv
import datetime as dt
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import CT, path, read_json, write_json, now_utc, parse_ts, match_game, ct_date  # noqa: E402
from lines_math import fair_line  # noqa: E402
from market_edges import (LEAGUE, books, compare, dec, eff_dec, num, novig, load_multibook, finals, closes,  # noqa: E402
                          grade_one, clv_of, summarize)

LOG_COLS = ["date", "snapshot_utc", "sport", "league", "event_id", "espn_id", "commence_utc", "home", "away", "market",
            "lean_side", "lean_size", "dk_point", "dk_price", "pin_fair", "model", "model_fair", "model_edge", "agree",
            "point", "side", "price", "book"]
LEAN_MIN = {"spreads": 0.5, "totals": 0.5, "h2h": 0.015}
MODEL_MIN = {"spreads": 1.0, "totals": 1.5, "h2h": 0.02}
MAIN_BOOKS_ORDER = ["draftkings", "fanduel", "betmgm", "kalshi"]


def sides(market, three):
    if market == "totals":
        return [("over", "price_home"), ("under", "price_away")]
    return [("home", "price_home"), ("away", "price_away")] + ([("draw", "price_draw")] if three else [])


def pin_fair(group, league):
    """Pinnacle's fair line for the first side (home spread / total) or its no-vig probabilities (moneyline)."""
    by = {r["book"]: r for r in group}
    r = by.get("pinnacle")
    if r is None:
        return None, None
    m = group[0]["market"]
    three = m == "h2h" and num(r.get("price_draw")) is not None
    ps = [num(r.get(c)) for _, c in sides(m, three)]
    if any(p is None for p in ps):
        return None, None
    nv = novig(ps)
    if m == "h2h":
        return None, nv
    first = "home" if m == "spreads" else "over"
    return fair_line(league, m, first, num(r.get("point")), nv[0]), nv


def soft_line(row, league):
    """A book's own 50/50 line (its point adjusted for its own price), for comparing books on different prices."""
    m = row["market"]
    ps = [num(row.get("price_home")), num(row.get("price_away"))]
    if None in ps or num(row.get("point")) is None:
        return None
    first = "home" if m == "spreads" else "over"
    return fair_line(league, m, first, num(row.get("point")), novig(ps)[0])


def models():
    """Model fair numbers keyed by league: list of dicts with home/away/start/espn_id and fair values."""
    out = {}
    for lg in ("cbb", "nba", "nhl"):
        g = read_json(path("sports", lg, "fair_lines_latest.json"), []) or []
        out[lg] = [{"home": x.get("homeName"), "away": x.get("awayName"), "start": parse_ts(x["startUtc"]),
                    "espn_id": str(x.get("gameId")), "spread": num(x.get("fairHomeSpread")), "total": num(x.get("fairTotal")),
                    "homeWin": num(x.get("homeWinProb"))} for x in g if x.get("startUtc") and x.get("homeName")]
    return out


def build(now=None, log=True):
    now = now or now_utc()
    primary, other, ref_books, fees = books()
    roles = dict({b: "primary" for b in primary}, **{b: "other" for b in other})
    days = {str(now.date() - dt.timedelta(days=d)) for d in (0, 1)}
    rows = load_multibook(days)
    latest, first_snap = {}, {}
    for r in rows:
        latest[r["sport"]] = max(latest.get(r["sport"], ""), r["snapshot_utc"])
    today = ct_date(now)
    for r in rows:                                    # first snapshot of the Central day, for "moved today"
        if ct_date(r["snapshot_utc"]) == today:
            first_snap[r["sport"]] = min(first_snap.get(r["sport"], "9"), r["snapshot_utc"])
    groups, opens = {}, {}
    for r in rows:
        k = (r["sport"], r["event_id"], r["market"])
        if r["snapshot_utc"] == latest[r["sport"]] and parse_ts(r["commence_utc"]) > now:
            groups.setdefault(k, []).append(r)
        if r["snapshot_utc"] == first_snap.get(r["sport"]):
            opens.setdefault(k, []).append(r)
    mods = models()
    games = {}
    log_rows = []
    for (sport, eid, market), g in groups.items():
        league = LEAGUE.get(sport, sport)
        g0 = g[0]
        gm = games.setdefault((sport, eid), {"sport": sport, "league": league, "eventId": eid, "start": g0["commence_utc"],
                                             "home": g0["home"], "away": g0["away"], "snapshot": g0["snapshot_utc"], "markets": {}})
        three = market == "h2h" and any(num(r.get("price_draw")) is not None for r in g)
        bk = {}
        for r in g:
            bk[r["book"]] = {"point": num(r.get("point")), "home": num(r.get("price_home")), "away": num(r.get("price_away")),
                             "draw": num(r.get("price_draw")), "role": roles.get(r["book"], "reference")}
        fair, nv = pin_fair(g, league)
        cands = compare(g, list(primary) + list(other), ref_books, g0["snapshot_utc"], fees, roles, league)
        best = {}
        for c in cands:
            if c["role"] != "primary":
                continue
            if c["side"] not in best or c["ev"] > best[c["side"]]["ev"]:
                best[c["side"]] = {"book": c["book"], "price": c["price"], "point": c["point"], "ev": c["ev"]}
        if not best:                                   # no Pinnacle: best payout among the main apps
            for side, _ in sides(market, three):
                key = {"over": "home", "under": "away"}.get(side, side)
                for b in primary:
                    r = bk.get(b)
                    pr = r.get(key) if r else None
                    if pr is None:
                        continue
                    if side not in best or eff_dec(pr, fees.get(b)) > eff_dec(best[side]["price"], fees.get(best[side]["book"])):
                        pt = r["point"]
                        best[side] = {"book": b, "price": int(pr), "ev": None,
                                      "point": None if market == "h2h" or pt is None else (-pt if side == "away" else pt)}
        # lean: Pinnacle fair vs DraftKings (or the first main app with a line)
        ref_main = next((b for b in MAIN_BOOKS_ORDER if b in bk), None)
        lean = None
        if ref_main and (fair is not None or nv is not None):
            r = next(x for x in g if x["book"] == ref_main)
            if market == "h2h":
                ps = [num(r.get(c)) for _, c in sides(market, three)]
                if None not in ps:
                    soft = novig(ps)
                    d = nv[0] - soft[0]
                    lean = {"side": "home" if d > 0 else "away", "size": round(abs(d), 4), "units": "prob",
                            "pinFair": [round(x, 4) for x in nv], "vsBook": ref_main}
            else:
                sl = soft_line(r, league)
                if sl is not None and fair is not None:
                    d = (sl - fair)                       # spreads: Pinnacle more negative than the app -> home; totals: higher -> over
                    side = ("home" if d > 0 else "away") if market == "spreads" else ("over" if fair > sl else "under")
                    lean = {"side": side, "size": round(abs(d), 2), "units": "points", "pinFair": fair, "bookFair": sl, "vsBook": ref_main}
        moved = None
        og = opens.get((sport, eid, market))
        if og and og[0]["snapshot_utc"] != g0["snapshot_utc"]:
            o = {r["book"]: r for r in og}
            moved = {}
            for b in ("pinnacle", "draftkings"):
                if b in o and b in bk:
                    if market == "h2h":
                        a0, a1 = num(o[b].get("price_home")), bk[b]["home"]
                        if a0 is not None and a1 is not None:
                            moved[b] = {"from": int(a0), "to": int(a1)}
                    else:
                        p0, p1 = num(o[b].get("point")), bk[b]["point"]
                        if p0 is not None and p1 is not None:
                            moved[b] = {"from": p0, "to": p1}
            moved["since"] = og[0]["snapshot_utc"]
        gm["markets"][market] = {"books": bk, "best": best, "lean": lean, "moved": moved}
        # H13 log (morning snapshots, one row per game and market per day)
        if log and lean and lean["size"] >= LEAN_MIN[market] and ref_main == "draftkings" and market in ("spreads", "totals", "h2h"):
            mlist = mods.get(league) or []
            mm, swapped = match_game(g0["home"], g0["away"], parse_ts(g0["commence_utc"]), mlist) if mlist else (None, False)
            model_fair = model_edge = None
            mname = ""
            r = next(x for x in g if x["book"] == "draftkings")
            if mm and not swapped:
                mname = league
                if market == "spreads" and mm["spread"] is not None:
                    model_fair = mm["spread"]
                    model_edge = round(num(r["point"]) - model_fair, 2)       # + = model likes home at DK's number
                elif market == "totals" and mm["total"] is not None:
                    model_fair = mm["total"]
                    model_edge = round(model_fair - num(r["point"]), 2)       # + = model likes over
                elif market == "h2h" and mm["homeWin"] is not None:
                    ps = [num(r.get("price_home")), num(r.get("price_away"))]
                    if None not in ps:
                        model_fair = mm["homeWin"]
                        model_edge = round(model_fair - novig(ps)[0], 4)      # + = model likes home
            pos = {"spreads": "home", "totals": "over", "h2h": "home"}[market]
            agree = ""
            if model_edge is not None:
                if abs(model_edge) < MODEL_MIN[market]:
                    agree = "neutral"
                else:
                    agree = "agree" if (model_edge > 0) == (lean["side"] == pos) else "disagree"
            side = lean["side"]
            col = "price_home" if side in ("home", "over") else "price_away"
            pt = num(r.get("point"))
            log_rows.append({"date": str(today), "snapshot_utc": g0["snapshot_utc"], "sport": sport, "league": league, "event_id": eid,
                             "espn_id": mm["espn_id"] if mm and not swapped else "", "commence_utc": g0["commence_utc"],
                             "home": g0["home"], "away": g0["away"], "market": market, "lean_side": side, "lean_size": lean["size"],
                             "dk_point": pt, "dk_price": r.get(col), "pin_fair": lean["pinFair"] if market != "h2h" else round(lean["pinFair"][0], 4),
                             "model": mname, "model_fair": model_fair, "model_edge": model_edge, "agree": agree or "no-model",
                             "point": None if market == "h2h" else (pt if side in ("home", "over", "under") else -pt), "side": side,
                             "price": r.get(col), "book": "draftkings"})
    board = sorted(games.values(), key=lambda x: (x["start"], x["sport"], x["home"]))
    write_json(path("data", "site", "odds_board.json"), {
        "builtAt": now.isoformat(timespec="minutes"), "snapshots": latest, "primaryBooks": primary, "otherBooks": other,
        "referenceBooks": ref_books, "fees": fees,
        "about": "Every book's line and price from the latest paid snapshot. best = the best price on the owner's four apps "
                 "(ev vs Pinnacle's fair price when Pinnacle has the game). lean = how far Pinnacle's fair line is from DraftKings' "
                 "(points, or win probability for moneylines) and which side it favors. moved = Pinnacle and DraftKings since the "
                 "first snapshot of the day.",
        "games": board})
    logged = 0
    if log and log_rows and now.astimezone(CT).hour < 12:   # morning snapshot only
        f = path("data", "lean_model", f"{today}.csv")
        os.makedirs(os.path.dirname(f), exist_ok=True)
        seen = set()
        if os.path.exists(f):
            with open(f, newline="") as fh:
                seen = {(r["event_id"], r["market"]) for r in csv.DictReader(fh)}
        new = [r for r in log_rows if (r["event_id"], r["market"]) not in seen]
        if new:
            fresh = not os.path.exists(f)
            with open(f, "a", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=LOG_COLS, extrasaction="ignore")
                if fresh:
                    w.writeheader()
                w.writerows(new)
            logged = len(new)
    print(f"odds board: {len(board)} games; lean + model log: {logged} new rows")
    return board


def grade(now=None):
    now = now or now_utc()
    rows = []
    for f in sorted(glob.glob(path("data", "lean_model", "2*.csv"))):
        with open(f, newline="") as fh:
            rows += list(csv.DictReader(fh))
    fin, cl = finals(), closes()
    graded = []
    for c in rows:
        lg = c["league"]
        games = fin.get(lg, {})
        f = games.get(c["espn_id"]) if c.get("espn_id") else None
        swapped = False
        if f is None and games:
            cands = [{"home": g["home"], "away": g["away"], "start": parse_ts(g["start_utc"]), "espn_id": e} for e, g in games.items()
                     if abs((parse_ts(g["start_utc"]) - parse_ts(c["commence_utc"])).total_seconds()) < 8 * 3600]
            m, swapped = match_game(c["home"], c["away"], parse_ts(c["commence_utc"]), cands) if cands else (None, False)
            f = games.get(m["espn_id"]) if m else None
        if f is None or num(c.get("price")) is None:
            continue
        if not swapped:
            swapped = match_game(c["home"], c["away"], parse_ts(c["commence_utc"]), [{"home": f["home"], "away": f["away"], "start": parse_ts(f["start_utc"])}])[1]
        b = {"side": c["side"], "market": c["market"], "point": c["point"], "league": lg, "sport": c["sport"], "price": c["price"]}
        won, wt = grade_one(b, f, swapped)
        price = num(c["price"])
        profit = 0.0 if won is None else wt * ((dec(price) - 1) if won else -1)
        graded.append({"date": c["date"], "league": lg, "market": c["market"], "agree": c["agree"], "game": f"{c['away']} at {c['home']}",
                       "side": c["side"], "point": num(c["point"]), "price": int(price), "leanSize": num(c["lean_size"]),
                       "modelEdge": num(c["model_edge"]), "won": won, "wt": wt, "profit": round(profit, 4), "ev": 0.0,
                       "clv": clv_of(b, cl.get((lg, f["espn_id"]))) if not swapped else None})
    rec = {"builtAt": now.isoformat(timespec="minutes"),
           "all": summarize(graded),
           "byAgreement": {a: summarize([g for g in graded if g["agree"] == a]) for a in ("agree", "disagree", "neutral", "no-model")},
           "byLeague": {lg: {a: summarize([g for g in graded if g["league"] == lg and g["agree"] == a]) for a in ("agree", "disagree")}
                        for lg in sorted({g["league"] for g in graded})},
           "byLeanSize": {b: summarize([g for g in graded if g["market"] != "h2h" and (g["leanSize"] or 0) >= lo and (g["leanSize"] or 0) < hi])
                          for b, lo, hi in (("0.5-1 pt", 0.5, 1.0), ("1-2 pts", 1.0, 2.0), ("2+ pts", 2.0, 99))},
           "recent": sorted(graded, key=lambda g: g["date"], reverse=True)[:25],
           "note": "H13: DraftKings' price on the side Pinnacle's fair line leans to, logged once per game each morning; 'agree' = our model "
                   "points the same way by a clear margin. Decision at 300 graded 'agree' bets: closing value above zero and return >= 0 "
                   "in two separate periods, and better than 'disagree'. A test only; it changes no pick."}
    write_json(path("data", "site", "lean_model_record.json"), rec)
    a = rec["byAgreement"]["agree"]
    print(f"lean + model record: {rec['all']['bets']} bets; agree {a['bets']} ({a['won']}-{a['lost']}), units {a['units']}")
    return rec


if __name__ == "__main__":
    grade() if "--grade" in sys.argv else build()
