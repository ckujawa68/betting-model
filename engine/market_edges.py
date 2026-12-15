"""Market scanner (hypothesis H10): prices on the owner's apps (and other Indiana apps) that beat Pinnacle's fair price.

The soccer timing study (58,740 matches, 2018-26) found that when a soft book's price sits above the market at
the same moment, the market closes toward it (true-close CLV +3.8% and +4.9% in two periods). This scanner looks
for the same thing every snapshot: the paid snapshot (odds/multibook/, 10 books at once) gives the owner's four
apps (odds/books.json "primary": DraftKings, FanDuel, BetMGM, Kalshi), four other Indiana apps ("other") and Pinnacle
at the same moment. Pinnacle's prices with the margin removed (no-vig) are the fair price; any price above it is a
positive expected-value bet if Pinnacle is right. Exchange prices (Kalshi) get their trading fee added first
(taker fee 0.07 x P x (1 - P) per $1 contract), so their edges are after fees.

  python engine/market_edges.py           scan the latest snapshot: data/site/market_edges.json (today's list for
                                          the picks run) and data/market_edges/<UTC date>.csv (every price at or
                                          above fair, for grading)
  python engine/market_edges.py --grade   grade every logged bet against final scores: data/site/market_edges_record.json

Rules: spreads and totals are compared at Pinnacle's line, or on a different number up to 1.5 points away after
moving Pinnacle's fair probability to that number with how often games land on each number in between
(engine/lines_math.py; such rows carry ref_point); a Pinnacle price last updated more than 60 minutes before the book's is treated as stale and skipped
(Pinnacle's prices come from its public website with a delay). When Pinnacle has no price, the average no-vig
price of the other reference books stands in (refBook "consensus"). The record grades one bet per game, market
and side: the best price in the first snapshot that showed it, separately for the four main apps and the others.
data/site/market_edges.json: "candidates" are the best main-app price per game, market and side (ev >= +0.5%);
"otherBigEdges" are other apps at +3% or better that beat the best main-app price by 2+ points (a short list the
owner can use to decide whether an app is worth downloading).
"""
import csv
import datetime as dt
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, read_json, write_json, now_utc, parse_ts, match_game  # noqa: E402
from lines_math import side_shift  # noqa: E402

LEAGUE = {"basketball_ncaab": "cbb", "basketball_nba": "nba", "icehockey_nhl": "nhl", "americanfootball_nfl": "nfl",
          "americanfootball_ncaaf": "cfb", "soccer_epl": "epl"}
STALE_MIN = 60
LOG_COLS = ["snapshot_utc", "sport", "league", "event_id", "espn_id", "commence_utc", "home", "away", "market", "side",
            "point", "book", "role", "price", "ref_book", "ref_price", "fair_prob", "ev", "ref_age_min", "book_age_min", "ref_point"]
MAX_CONVERT = 1.5                                         # compare different numbers only across 1.5 points or less
BIG_EV, BIG_MARGIN = 0.03, 0.02


def books():
    """(primary, other, reference, fees) from odds/books.json; an older file with one "bet" list counts as primary."""
    b = read_json(path("odds", "books.json"), {}) or {}
    return b.get("primary", b.get("bet", {})), b.get("other", {}), b.get("reference", {}), b.get("fees", {})


def eff_dec(american, fee=None):
    """Decimal payout per unit staked, after an exchange's taker fee (Kalshi: 0.07 x P x (1 - P) per $1 contract)."""
    if not fee:
        return dec(american)
    p = 1 / dec(american)                                 # contract price in dollars
    return 1 / (p + fee.get("rate", 0.07) * p * (1 - p))


def dec(american):
    a = float(american)
    return 1 + (a / 100 if a > 0 else 100 / -a)


def num(x):
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def novig(prices):
    """Fair probabilities from a list of American prices (two-way or three-way)."""
    inv = [1 / dec(p) for p in prices]
    s = sum(inv)
    return [x / s for x in inv]


def load_multibook(days):
    rows = []
    for f in sorted(glob.glob(path("odds", "multibook", "2*.csv"))):
        if days is not None and os.path.basename(f)[:10] not in days:
            continue
        with open(f, newline="") as fh:
            rows += list(csv.DictReader(fh))
    return rows


def espn_candidates(league, days_back=3, now=None):
    now = now or now_utc()
    out = {}
    for f in sorted(glob.glob(path("odds", "espn", "2*.csv")))[-(days_back + 8):]:
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                if r["league"] == league:
                    out[r["espn_id"]] = {"home": r["home"], "away": r["away"], "start": parse_ts(r["start_utc"]), "espn_id": r["espn_id"]}
    return list(out.values())


def sides_for(market, three_way):
    if market == "totals":
        return [("over", "price_home"), ("under", "price_away")]
    s = [("home", "price_home"), ("away", "price_away")]
    return s + [("draw", "price_draw")] if three_way else s


def compare(group, bet_books, ref_books, snap, fees=None, roles=None, league=None):
    """group: rows of one snapshot x event x market. Returns candidate dicts (one per bet book and side).
    A book on a different number than Pinnacle (up to 1.5 points away) is compared after converting Pinnacle's fair
    probability to that number (engine/lines_math.py); such rows carry ref_point = Pinnacle's number."""
    fees, roles = fees or {}, roles or {}
    by_book = {r["book"]: r for r in group}
    market = group[0]["market"]
    three = market == "h2h" and any(num(r.get("price_draw")) for r in group)

    def fair_from(r):
        cols = [c for _, c in sides_for(market, three)]
        ps = [num(r.get(c)) for c in cols]
        if any(p is None for p in ps):
            return None
        return novig(ps)
    ref = by_book.get("pinnacle")
    fair, ref_name, ref_point, ref_upd = None, None, None, None
    if ref is not None and fair_from(ref):
        fair, ref_name, ref_point, ref_upd = fair_from(ref), "pinnacle", num(ref.get("point")), ref.get("book_last_update")
    else:
        others = [by_book[b] for b in ref_books if b != "pinnacle" and b in by_book and fair_from(by_book[b])]
        pts = {num(r.get("point")) for r in others}
        if others and len(pts) == 1:
            fs = [fair_from(r) for r in others]
            fair = [sum(f[k] for f in fs) / len(fs) for k in range(len(fs[0]))]
            ref_name, ref_point, ref_upd = "consensus", pts.pop(), max((r.get("book_last_update") or "") for r in others)
    if fair is None:
        return []
    out = []
    snap_t = parse_ts(snap)
    ref_age = (snap_t - parse_ts(ref_upd)).total_seconds() / 60 if ref_upd else None
    for b in bet_books:
        r = by_book.get(b)
        if r is None:
            continue
        fair_b = fair
        if market in ("spreads", "totals"):
            bp = num(r.get("point"))
            if bp is None or ref_point is None or abs(bp - ref_point) > MAX_CONVERT + 1e-9:
                continue
            if abs(bp - ref_point) > 1e-9:               # different number: move the fair price to the book's number
                if not league:
                    continue
                first = "home" if market == "spreads" else "over"
                g = side_shift(league, market, first, ref_point, bp)
                f0 = min(max(fair[0] + g, 0.01), 0.99)
                fair_b = [f0, 1 - f0]
        book_age = (snap_t - parse_ts(r["book_last_update"])).total_seconds() / 60 if r.get("book_last_update") else None
        if ref_age is not None and book_age is not None and ref_age - book_age > STALE_MIN:
            continue                                     # Pinnacle's price is much older than the book's: stale reference
        for k, (side, col) in enumerate(sides_for(market, three)):
            price = num(r.get(col))
            if price is None:
                continue
            ev = eff_dec(price, fees.get(b)) * fair_b[k] - 1
            pt = num(r.get("point"))
            side_point = None if market == "h2h" else (pt if side in ("home", "over", "under") else -pt)
            ref_r = by_book.get("pinnacle") if ref_name == "pinnacle" else None
            out.append({"side": side, "point": side_point, "book": b, "role": roles.get(b, "primary"), "price": int(price),
                        "fee": bool(fees.get(b)), "ref_book": ref_name,
                        "ref_price": int(num(ref_r.get(col))) if ref_r is not None and num(ref_r.get(col)) is not None else None,
                        "fair_prob": round(fair_b[k], 4), "ev": round(ev, 4),
                        "ref_point": None if market == "h2h" or ref_point is None or abs(num(r.get("point")) - ref_point) < 1e-9 else ref_point,
                        "ref_age_min": None if ref_age is None else round(ref_age), "book_age_min": None if book_age is None else round(book_age)})
    return out


def scan(now=None):
    now = now or now_utc()
    primary, other, ref_books, fees = books()
    roles = dict({b: "primary" for b in primary}, **{b: "other" for b in other})
    bet_books = list(primary) + list(other)
    days = {str((now - dt.timedelta(days=d)).date()) for d in (0, 1)}
    rows = load_multibook(days)
    latest = {}
    for r in rows:
        latest[r["sport"]] = max(latest.get(r["sport"], ""), r["snapshot_utc"])
    groups = {}
    for r in rows:
        if r["snapshot_utc"] != latest[r["sport"]]:
            continue
        if parse_ts(r["commence_utc"]) <= parse_ts(r["snapshot_utc"]):
            continue                                     # started already: not a pregame price
        groups.setdefault((r["sport"], r["event_id"], r["market"]), []).append(r)
    cands, compared, by_book = [], 0, {}
    espn = {}
    for (sport, eid, market), g in groups.items():
        league = LEAGUE.get(sport, sport)
        res = compare(g, bet_books, ref_books, g[0]["snapshot_utc"], fees, roles, league)
        compared += len(res)
        if not res:
            continue
        if league not in espn:
            espn[league] = espn_candidates(league, now=now)
        m, swapped = match_game(g[0]["home"], g[0]["away"], parse_ts(g[0]["commence_utc"]), espn[league]) if espn[league] else (None, False)
        for c in res:
            if c["ev"] < 0:
                continue
            by_book[c["book"]] = by_book.get(c["book"], 0) + 1
            cands.append(dict(c, snapshot_utc=g[0]["snapshot_utc"], sport=sport, league=league, event_id=eid,
                              espn_id=m["espn_id"] if m else "", commence_utc=g[0]["commence_utc"],
                              home=g[0]["home"], away=g[0]["away"], market=market))
    cands.sort(key=lambda c: -c["ev"])
    # log every price at or above fair (idempotent per snapshot)
    os.makedirs(path("data", "market_edges"), exist_ok=True)
    logged = 0
    for snap in sorted({c["snapshot_utc"] for c in cands}):
        f = path("data", "market_edges", f"{snap[:10]}.csv")
        seen = set()
        if os.path.exists(f):
            with open(f, newline="") as fh:
                seen = {(r["snapshot_utc"], r["sport"]) for r in csv.DictReader(fh)}
        new = [c for c in cands if c["snapshot_utc"] == snap and (snap, c["sport"]) not in seen]
        if not new:
            continue
        fresh = not os.path.exists(f)
        cols = LOG_COLS
        if not fresh:                                    # keep the file's own columns (older files lack ref_point)
            with open(f, newline="") as fh:
                cols = next(csv.reader(fh), LOG_COLS) or LOG_COLS
        with open(f, "a", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            if fresh:
                w.writeheader()
            w.writerows(new)
        logged += len(new)
    best, best_other = {}, {}
    for c in cands:                                      # best price per game, market and side: main apps, other apps
        k = (c["event_id"], c["market"], c["side"])
        pool = best if c["role"] == "primary" else best_other
        if k not in pool or c["ev"] > pool[k]["ev"]:
            pool[k] = c
    top = sorted(best.values(), key=lambda c: -c["ev"])
    big = sorted((c for k, c in best_other.items() if c["ev"] >= BIG_EV and c["ev"] >= (best[k]["ev"] if k in best else 0) + BIG_MARGIN),
                 key=lambda c: -c["ev"])
    for c in big:
        k = (c["event_id"], c["market"], c["side"])
        c["best_main"] = {"book": best[k]["book"], "price": best[k]["price"], "ev": best[k]["ev"]} if k in best else None
    write_json(path("data", "site", "market_edges.json"), {
        "builtAt": now.isoformat(timespec="minutes"), "snapshots": latest, "primaryBooks": primary, "otherBooks": other,
        "referenceBooks": ref_books, "fees": fees,
        "rule": "fair = Pinnacle no-vig at the same moment (spreads and totals moved to the book's number when it differs by up to 1.5 points); ev = decimal price (after exchange fees) x fair - 1",
        "compared": compared, "positive": len(cands), "positiveByBook": by_book,
        "atLeast1pct": sum(1 for c in top if c["ev"] >= 0.01), "candidates": [c for c in top if c["ev"] >= 0.005][:80],
        "otherBigEdges": big[:10]})
    print(f"market edges: {compared} prices compared, {len(cands)} at or above fair, {sum(1 for c in top if c['ev'] >= 0.01)} "
          f"main-app games/sides at +1% or better, {len(big)} big edges on other apps; logged {logged}")
    return top


# ---------------------------------------------------------------- grading
LAST_GRADED = []


def finals():
    out = {}
    for f in glob.glob(path("data", "results", "2*.csv")):
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                if str(r.get("completed")) == "True" and num(r.get("home_score")) is not None:
                    out.setdefault(r["league"], {})[r["espn_id"]] = r
    return out


def closes():
    out = {}
    for f in glob.glob(path("data", "game_lines", "2*.csv")):
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                out[(r["league"], r["espn_id"])] = r
    return out


def grade_one(c, fin, home_swapped):
    hs, as_ = num(fin["home_score"]), num(fin["away_score"])
    if home_swapped:
        hs, as_ = as_, hs                               # the odds feed listed the teams the other way round
    side, m, pt = c["side"], c["market"], num(c["point"])
    if m == "h2h":
        if side == "draw":
            return 1.0 if hs == as_ else 0.0, 1.0
        won = hs > as_ if side == "home" else as_ > hs
        return (None, 1.0) if hs == as_ and c["league"] not in ("epl",) and c["sport"] != "soccer_epl" else (1.0 if won else 0.0, 1.0)
    diff = (hs - as_ + pt) if (m == "spreads" and side == "home") else (as_ - hs + pt) if m == "spreads" else \
        (hs + as_ - pt) if side == "over" else (pt - hs - as_)
    q = abs((abs(pt) * 4) % 2 - 1) < 1e-9                # quarter line: two half-stakes
    halves = [diff + 0.25, diff - 0.25] if q else [diff, diff]
    s = sum((h > 0) - (h < 0) for h in halves)
    if s == 0:
        return None, 1.0
    return (1.0 if s > 0 else 0.0), (1.0 if abs(s) == 2 else 0.5)


def clv_of(c, close, fee=None):
    """Closing value against DraftKings' close: points for spreads and totals, expected value at the close's no-vig
    price for moneylines."""
    if not close:
        return None
    m, side = c["market"], c["side"]
    if m == "spreads":
        ch = num(close.get("close_home_spread"))
        if ch is None or num(c["point"]) is None:
            return None
        return round(num(c["point"]) - (ch if side == "home" else -ch), 2)
    if m == "totals":
        ct = num(close.get("close_total"))
        if ct is None:
            return None
        return round((ct - num(c["point"])) if side == "over" else (num(c["point"]) - ct), 2)
    h, a, d = num(close.get("close_home_ml")), num(close.get("close_away_ml")), num(close.get("close_draw_ml"))
    if h is None or a is None:
        return None
    ps = novig([h, a] + ([d] if d is not None else []))
    k = {"home": 0, "away": 1, "draw": 2}[side]
    if k >= len(ps):
        return None
    return round(eff_dec(num(c["price"]), fee) * ps[k] - 1, 4)


def summarize(bets):
    w = sum(b["won"] * b["wt"] for b in bets if b["won"] is not None)
    l = sum((1 - b["won"]) * b["wt"] for b in bets if b["won"] is not None)
    units = sum(b["profit"] for b in bets)
    n = sum(1 for b in bets if b["won"] is not None)
    clv = [b["clv"] for b in bets if b["clv"] is not None and b["market"] == "h2h"]
    pts = [b["clv"] for b in bets if b["clv"] is not None and b["market"] != "h2h"]
    return {"bets": len(bets), "graded": n, "won": round(w, 1), "lost": round(l, 1), "pushes": len(bets) - n,
            "units": round(units, 2), "roi": round(units / len(bets), 4) if bets else None,
            "avgClaimedEv": round(sum(b["ev"] for b in bets) / len(bets), 4) if bets else None,
            "moneylineEvAtClose": round(sum(clv) / len(clv), 4) if clv else None, "moneylineClvN": len(clv),
            "pointsVsClose": round(sum(pts) / len(pts), 2) if pts else None, "pointsClvN": len(pts)}


def grade(now=None):
    now = now or now_utc()
    rows = []
    for f in sorted(glob.glob(path("data", "market_edges", "2*.csv"))):
        with open(f, newline="") as fh:
            rows += list(csv.DictReader(fh))
    first = {}
    for r in sorted(rows, key=lambda r: (r["snapshot_utc"], -float(r["ev"]))):
        r["role"] = r.get("role") or "primary"
        k = (r["sport"], r["event_id"], r["market"], r["side"], r["role"])
        if k not in first:
            first[k] = r                                  # earliest snapshot, best price in it, per role
    fin, cl = finals(), closes()
    fees = books()[3] or {}
    graded = []
    for c in first.values():
        lg = c["league"]
        games = fin.get(lg, {})
        f, swapped = (games.get(c["espn_id"]), False) if c.get("espn_id") else (None, False)
        if f is None and games:
            cands = [{"home": g["home"], "away": g["away"], "start": parse_ts(g["start_utc"]), "espn_id": e} for e, g in games.items()
                     if abs((parse_ts(g["start_utc"]) - parse_ts(c["commence_utc"])).total_seconds()) < 8 * 3600]
            m, swapped = match_game(c["home"], c["away"], parse_ts(c["commence_utc"]), cands) if cands else (None, False)
            f = games.get(m["espn_id"]) if m else None
        if f is None:
            continue
        if c.get("espn_id") and f["home"] and c["home"] and not swapped:
            swapped = match_game(c["home"], c["away"], parse_ts(c["commence_utc"]), [{"home": f["home"], "away": f["away"], "start": parse_ts(f["start_utc"])}])[1]
        won, wt = grade_one(c, f, swapped)
        price = num(c["price"])
        fee = fees.get(c["book"])
        profit = 0.0 if won is None else wt * ((eff_dec(price, fee) - 1) if won else -1)
        graded.append({"date": c["commence_utc"][:10], "sport": c["sport"], "league": lg, "game": f"{c['away']} at {c['home']}",
                       "market": c["market"], "side": c["side"], "point": num(c["point"]), "book": c["book"], "role": c["role"], "price": int(price),
                       "ev": float(c["ev"]), "won": won, "wt": wt, "profit": round(profit, 4),
                       "clv": clv_of(c, cl.get((lg, f["espn_id"])), fee) if not swapped else None,
                       "closeMin": num((cl.get((lg, f["espn_id"])) or {}).get("minutes_before_start")),
                       "final": f"{f['away']} {f['away_score']}, {f['home']} {f['home_score']}"})
    global LAST_GRADED
    LAST_GRADED = graded                                 # every graded bet, for engine/model_league.py
    band = lambda e: "3%+" if e >= 0.03 else "1-3%" if e >= 0.01 else "0-1%"  # noqa: E731
    main = [g for g in graded if g["role"] == "primary"]
    rec = {"builtAt": now.isoformat(timespec="minutes"), "all": summarize(main),
           "otherApps": summarize([g for g in graded if g["role"] == "other"]),
           "byEv": {b: summarize([g for g in main if band(g["ev"]) == b]) for b in ("0-1%", "1-3%", "3%+")},
           "byMarket": {m: summarize([g for g in main if g["market"] == m]) for m in sorted({g["market"] for g in main})},
           "bySport": {s: summarize([g for g in main if g["sport"] == s]) for s in sorted({g["sport"] for g in main})},
           "byBook": {b: summarize([g for g in graded if g["book"] == b]) for b in sorted({g["book"] for g in graded})},
           "recent": sorted(graded, key=lambda g: g["date"], reverse=True)[:25],
           "note": "One bet per game, market and side: the best price on the owner's four apps (all, byEv, byMarket, bySport) or on the "
                   "other Indiana apps (otherApps) in the first snapshot at or above Pinnacle's fair price; Kalshi after its taker fee. "
                   "Hypothesis H10 needs 300+ graded bets with positive closing value and return before it changes a rule."}
    write_json(path("data", "site", "market_edges_record.json"), rec)
    a = rec["all"]
    print(f"market edges record: {a['bets']} bets, {a['won']}-{a['lost']}-{a['pushes']}, units {a['units']}, roi {a['roi']}")
    return rec


if __name__ == "__main__":
    grade() if "--grade" in sys.argv else scan()
