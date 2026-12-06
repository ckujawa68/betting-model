"""Pre-game check: has the market moved toward or away from today's picks since the morning?

The morning snapshot (6:17 AM Eastern) prices every book; picks are made from it at about 7:30 AM Eastern. About an hour
before the first pick's game, one more paid snapshot of every book is bought for the sports with picks (same
credits as the old fixed 6:37 PM Eastern snapshot, which now skips sports already re-checked), and this script compares
each pick's morning price with the current one on the owner's four apps, DraftKings' half-hourly line from ESPN,
and Pinnacle's fair price (the sharp market).

  python engine/pregame.py --plan              print the sports (Odds API keys) to re-price now, or nothing;
                                               used by the half-hourly lines workflow (records the pull in
                                               odds/pregame_state.json so it happens once a day)
  python engine/pregame.py --report [--picks F] compare today's picks (from F, a JSON export of the bets, or
                                               data/picks/real_picks.json) with the latest prices:
                                               data/site/pregame.json and data/pregame/<date>.csv
  python engine/pregame.py --grade             does following the pre-game verdicts beat betting everything in
                                               the morning? data/site/pregame_record.json

Verdicts (for the owner's bet, not the pick: picks are always recorded and graded at the morning line):
  BET NOW        edge still there and the sharp market moved our way (the price is likely to get worse)
  STILL GOOD     edge still there, market steady
  SMALLER STAKE  edge still there at the new price, but the sharp market moved against us
  SKIP           edge gone at the best current price (or a fill pick that still has no edge)
Edge now = Pinnacle's fair probability now for our side at the best current line on the four apps (moved to that
number when needed), plus the part of our morning estimate that was not the market (halved when the sharp market
moved against us by 1.5 points of probability or more), minus the break-even of the best current price.
"""
import csv
import datetime as dt
import glob
import json
import os
import sys
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import CT, path, read_json, write_json, now_utc, parse_ts, ct_date, match_game, norm  # noqa: E402
from lines_math import side_shift  # noqa: E402
from market_edges import books, eff_dec, num, novig, load_multibook, finals, closes, grade_one, clv_of  # noqa: E402

SPORT_KEY = {"cbb": "basketball_ncaab", "nba": "basketball_nba", "nhl": "icehockey_nhl", "nfl": "americanfootball_nfl"}
LEAGUE_OF = {v: k for k, v in SPORT_KEY.items()}
MARKET = {"spread": "spreads", "puckline": "spreads", "total": "totals", "moneyline": "h2h"}
EARLIEST_ET = (10, 30)          # picks starting before 10:30 AM Eastern are too close to the brief for a re-check
ET = ZoneInfo("America/New_York")
WINDOW_MIN = (40, 80)           # buy the pre-game snapshot 40-80 minutes before the first pick's game
MIN_CREDITS = 40
STATE = path("odds", "pregame_state.json")
LOG_COLS = ["date", "reported_utc", "id", "league", "espn_id", "commence_utc", "home", "away", "market", "side", "edge_tier",
            "morning_point", "morning_price", "morning_book", "now_point", "now_price", "now_book", "pin_move", "edge_morning",
            "edge_now", "verdict"]


# ------------------------------------------------------------------ picks and games
def load_picks(file=None, day=None):
    day = day or ct_date(now_utc())
    if file:
        d = json.load(open(file))
        picks = d.get("real", d) if isinstance(d, dict) else d
    else:
        picks = read_json(path("data", "picks", "real_picks.json"), []) or []
    return [p for p in picks if str(p.get("date")) == str(day) and p.get("start")]


def start_of(p):
    s = str(p["start"]).split("[")[0]
    t = dt.datetime.fromisoformat(s)
    return (t if t.tzinfo else t.replace(tzinfo=CT)).astimezone(dt.timezone.utc)


def espn_names(day_strs):
    out = {}
    for f in sorted(glob.glob(path("odds", "espn", "2*.csv"))):
        if os.path.basename(f)[:10] not in day_strs:
            continue
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                k = r["espn_id"]                           # the line confirmed most recently is the current one
                if k not in out or r["last_seen_utc"] >= out[k]["last_seen_utc"]:
                    out[k] = r
    return out


def tokens_in(short, long_):
    a, b = set(norm(short).split()), set(norm(long_).split())
    return bool(a) and a <= b


def side_of(p, home, away, market):
    if market == "totals":
        return "over" if "over" in (str(p.get("side")) + " " + str(p.get("pick"))).lower() else "under"
    s = str(p.get("side") or "")
    if tokens_in(s, home) or norm(s) == norm(home):
        return "home"
    if tokens_in(s, away) or norm(s) == norm(away):
        return "away"
    from common import name_sim
    return "home" if name_sim(s, home) >= name_sim(s, away) else "away"


def side_line(row, side, market):
    """(point, price) for our side from a multibook row."""
    pt = num(row.get("point"))
    if market == "h2h":
        return None, num(row.get("price_home" if side == "home" else "price_away"))
    col = "price_home" if side in ("home", "over") else "price_away"
    return (pt if side in ("home", "over", "under") else (None if pt is None else -pt)), num(row.get(col))


def fair_for(row, side, market, league, at_point=None, max_conv=1.5):
    """Pinnacle's no-vig probability for our side, moved to at_point (our side's line) when given."""
    ph, pa = num(row.get("price_home")), num(row.get("price_away"))
    pd = num(row.get("price_draw"))
    if ph is None or pa is None:
        return None
    nv = novig([ph, pa] + ([pd] if pd is not None and market == "h2h" else []))
    p = nv[0] if side in ("home", "over") else nv[1]
    if market == "h2h" or at_point is None:
        return p
    own, _ = side_line(row, side, market)
    if own is None or abs(own - at_point) > max_conv + 1e-9:
        return None                                       # too far apart to convert safely
    return min(max(p + side_shift(league, market, side, own, at_point), 0.01), 0.99)


# ------------------------------------------------------------------ plan
def plan(now=None):
    now = now or now_utc()
    today = ct_date(now)
    st = read_json(STATE, {}) or {}
    if st.get("date") != str(today):
        st = {"date": str(today), "pulled": {}}
    rows = [r for r in load_multibook({str(now.date()), str(now.date() - dt.timedelta(days=1))}) if ct_date(r["commence_utc"]) == today]
    earliest = dt.datetime.combine(today, dt.time(*EARLIEST_ET), ET).astimezone(dt.timezone.utc)
    picks = [p for p in load_picks(day=today) if start_of(p) >= earliest]
    if picks:
        target = min(start_of(p) for p in picks)
        sports = sorted({SPORT_KEY[p["sport"]] for p in picks if p.get("sport") in SPORT_KEY})
        sports = [s for s in sports if any(r["sport"] == s for r in rows)] or sports
    else:
        later = [r for r in rows if parse_ts(r["commence_utc"]) >= earliest]
        if not later:
            return [], st
        target = min(parse_ts(r["commence_utc"]) for r in later)
        sports = sorted({r["sport"] for r in later})
    st["target"] = target.isoformat(timespec="minutes")
    mins = (target - now).total_seconds() / 60
    todo = [s for s in sports if s not in st["pulled"]]
    try:
        credits = int((read_json(path("odds", "credits.json"), {}) or {}).get("remaining"))
    except (TypeError, ValueError):
        credits = None
    if not todo or not (WINDOW_MIN[0] <= mins <= WINDOW_MIN[1]) or (credits is not None and credits < MIN_CREDITS):
        return [], st
    for s in todo:
        st["pulled"][s] = now.isoformat(timespec="minutes")
    write_json(STATE, st)
    return todo, st


# ------------------------------------------------------------------ report
def report(picks_file=None, now=None):
    now = now or now_utc()
    today = ct_date(now)
    primary, _, _, fees = books()
    days = {str(now.date()), str(now.date() - dt.timedelta(days=1))}
    rows = [r for r in load_multibook(days) if ct_date(r["snapshot_utc"]) == today]
    espn = espn_names(days | {str(now.date() + dt.timedelta(days=1))})
    out = []
    for p in load_picks(picks_file, today):
        market = MARKET.get(p.get("betType"))
        league = p.get("sport")
        start = start_of(p)
        item = {"id": p.get("id"), "league": league, "espnId": str(p.get("espnId") or ""), "pick": p.get("pick"), "game": p.get("game"), "start": start.isoformat(timespec="minutes"),
                "edgeTier": p.get("edgeTier"), "top3": bool(p.get("top3")), "number1": bool(p.get("number1")),
                "morning": {"book": p.get("bestBook") or "draftkings", "line": p.get("bestLine", p.get("line")), "price": p.get("bestOdds", p.get("odds"))}}
        if start <= now:
            item["verdict"], item["why"] = "STARTED", "game already started"
            out.append(item)
            continue
        sk = SPORT_KEY.get(league)
        e = espn.get(str(p.get("espnId") or ""))
        if market is None or (sk is None and e is None):
            item["verdict"], item["why"] = "CHECK APP", "this market is not in our price feed; check the line on your app"
            out.append(item)
            continue
        home = e["home"] if e else None
        away = e["away"] if e else None
        grp = [r for r in rows if r["sport"] == sk and r["market"] == market] if sk else []
        ev_rows = []
        if grp:
            cands = {}
            for r in grp:
                cands.setdefault(r["event_id"], {"home": r["home"], "away": r["away"], "start": parse_ts(r["commence_utc"]), "eid": r["event_id"]})
            hn, an = (home, away) if home else (None, None)
            if hn is None:                               # no ESPN row: parse "<away> at <home>"
                g = str(p.get("game", ""))
                sep = " at " if " at " in g else " vs. "
                an, hn = (g.split(sep, 1) + [""])[:2] if sep in g else ("", "")
                hn = hn.split(" (")[0]
            m, swapped = match_game(hn, an, start, list(cands.values()))
            if m is None:
                m = next((c for c in cands.values() if abs((c["start"] - start).total_seconds()) < 4 * 3600
                          and (tokens_in(hn, c["home"]) and tokens_in(an, c["away"]))), None)
            if m:
                ev_rows = [r for r in grp if r["event_id"] == m["eid"]]
                home, away = m["home"], m["away"]
        if not home:
            item["verdict"], item["why"] = "CHECK APP", "game not found in the price feeds"
            out.append(item)
            continue
        side = side_of(p, home, away, market)
        snaps = sorted({r["snapshot_utc"] for r in ev_rows})
        first, last = (snaps[0], snaps[-1]) if snaps else (None, None)
        at = lambda s, b: next((r for r in ev_rows if r["snapshot_utc"] == s and r["book"] == b), None)  # noqa: E731
        pick_line = num(p.get("line")) if market != "h2h" else None
        # Pinnacle: morning vs now, at the pick's line
        # (up to 4 points apart: a rough size of the move is enough here)
        pin0 = fair_for(at(first, "pinnacle"), side, market, league, pick_line, 4.0) if first and at(first, "pinnacle") else None
        pin1 = fair_for(at(last, "pinnacle"), side, market, league, pick_line, 4.0) if last and at(last, "pinnacle") else None
        base0 = num(p.get("pinnacleFairProb")) or pin0
        if base0 is None and num(p.get("odds")) is not None and num(p.get("oppOdds")) is not None:
            base0 = novig([num(p["odds"]), num(p["oppOdds"])])[0]
        move = None if pin0 is None or pin1 is None else round(pin1 - pin0, 4)
        # best current price on the four apps (latest snapshot), and DraftKings from ESPN (fresher)
        best = None
        for b in primary:
            r = at(last, b) if last else None
            if r is None:
                continue
            pt, pr = side_line(r, side, market)
            if pr is None:
                continue
            cand = {"book": b, "line": pt, "price": int(pr), "at": last}
            if best is None or _better(cand, best, market, league, fees, side):
                best = cand
        dk = None
        if e is not None and (last is None or parse_ts(e["last_seen_utc"]) > parse_ts(last)):
            if market == "spreads" and num(e.get("home_spread")) is not None:
                hs = num(e["home_spread"])
                dk = {"book": "draftkings", "line": hs if side == "home" else -hs,
                      "price": num(e.get("home_spread_price" if side == "home" else "away_spread_price")), "at": e["last_seen_utc"]}
            elif market == "totals" and num(e.get("total")) is not None:
                dk = {"book": "draftkings", "line": num(e["total"]), "price": num(e.get("over_price" if side == "over" else "under_price")),
                      "at": e["last_seen_utc"]}
            elif market == "h2h" and num(e.get("home_ml")) is not None:
                dk = {"book": "draftkings", "line": None, "price": num(e.get("home_ml" if side == "home" else "away_ml")), "at": e["last_seen_utc"]}
            if dk and dk["price"] is not None:
                dk["price"] = int(dk["price"])
                if best is None or best["book"] == "draftkings" or _better(dk, best, market, league, fees, side):
                    best = dk
        if best is None:
            item["verdict"], item["why"] = "CHECK APP", "no current price found for this game"
            out.append(item)
            continue
        est = num(p.get("estCover"))
        adjust = (est - base0) if (est is not None and base0 is not None) else 0.0
        if move is not None and move <= -0.015:
            adjust /= 2
        pin_last = at(last, "pinnacle") if last else None
        fair_now = fair_for(pin_last, side, market, league, best["line"]) if pin_last is not None else None
        if fair_now is None and base0 is not None:       # no Pinnacle now: morning baseline moved to the new number
            fair_now = base0 + (0 if market == "h2h" or pick_line is None or best["line"] is None
                                else side_shift(league, market, side, pick_line, best["line"]))
        be_now = 1 / eff_dec(best["price"], fees.get(best["book"]))
        edge_now = None if fair_now is None else round(fair_now + adjust - be_now, 4)
        edge0 = num(p.get("edge"))
        if edge_now is None:
            verdict, why = "CHECK APP", "no fair price to compare with"
        elif edge_now < 0.005:
            verdict = "SKIP"
            why = "still no edge (fill pick)" if p.get("edgeTier") == "fill" else "edge gone at the best current price"
        elif move is not None and move >= 0.01:
            verdict, why = "BET NOW", "sharp market moved our way; the price will likely get worse"
        elif move is not None and move <= -0.01:
            verdict, why = "SMALLER STAKE", "still an edge at the new price, but the sharp market moved against us"
        else:
            verdict, why = "STILL GOOD", "edge still there; market steady"
        item.update({"side": side, "market": market, "home": home, "away": away, "now": best, "draftkingsNow": dk,
                     "pinnacleMove": move, "edgeMorning": edge0, "edgeNow": edge_now, "verdict": verdict, "why": why,
                     "snapshots": {"morning": first, "latest": last}})
        out.append(item)
    order = {"BET NOW": 0, "STILL GOOD": 1, "SMALLER STAKE": 2, "SKIP": 3, "CHECK APP": 4, "STARTED": 5}
    out.sort(key=lambda x: (order.get(x["verdict"], 9), x["start"]))
    st = read_json(STATE, {}) or {}
    res = {"builtAt": now.isoformat(timespec="minutes"), "date": str(today), "target": st.get("target") if st.get("date") == str(today) else None,
           "picks": out,
           "about": "Pre-game check of today's picks. Picks stay recorded and graded at the morning line; the verdict is advice for your "
                    "own bet. pinnacleMove = change in Pinnacle's fair probability for our side since the morning (+ = toward us)."}
    write_json(path("data", "site", "pregame.json"), res)
    f = path("data", "pregame", f"{today}.csv")
    os.makedirs(os.path.dirname(f), exist_ok=True)
    fresh = not os.path.exists(f)
    with open(f, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=LOG_COLS, extrasaction="ignore")
        if fresh:
            w.writeheader()
        for x in out:
            if x["verdict"] in ("STARTED", "CHECK APP"):
                continue
            w.writerow({"date": str(today), "reported_utc": res["builtAt"], "id": x["id"], "league": x.get("league"), "espn_id": x.get("espnId"),
                        "commence_utc": x["start"], "home": x["home"], "away": x["away"], "market": x["market"], "side": x["side"],
                        "edge_tier": x.get("edgeTier"), "morning_point": x["morning"]["line"], "morning_price": x["morning"]["price"],
                        "morning_book": x["morning"]["book"], "now_point": x["now"]["line"], "now_price": x["now"]["price"],
                        "now_book": x["now"]["book"], "pin_move": x["pinnacleMove"], "edge_morning": x["edgeMorning"],
                        "edge_now": x["edgeNow"], "verdict": x["verdict"]})
    print(f"pre-game: {len(out)} picks; " + ", ".join(f"{k} {sum(1 for x in out if x['verdict'] == k)}" for k in order if any(x["verdict"] == k for x in out)))
    return res


def _better(a, b, market, league, fees, side):
    """Is price a a better bet than b on the same side? Different numbers: the probability a's number gains over
    b's, minus the extra break-even cost of a's price."""
    pa = 1 / eff_dec(a["price"], fees.get(a["book"]))
    pb = 1 / eff_dec(b["price"], fees.get(b["book"]))
    if market != "h2h" and a["line"] is not None and b["line"] is not None and abs(a["line"] - b["line"]) > 1e-9:
        return side_shift(league, market, side, b["line"], a["line"]) - (pa - pb) > 0
    return pa < pb


# ------------------------------------------------------------------ grade
def grade(now=None):
    """Morning price vs following the verdicts (skip SKIP, take the pre-game best price otherwise), per pick."""
    now = now or now_utc()
    rows = {}
    for f in sorted(glob.glob(path("data", "pregame", "2*.csv"))):
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                if parse_ts(r["reported_utc"]) <= parse_ts(r["commence_utc"]):
                    rows[r["id"]] = r                      # the last report before the game
    picks = {p.get("id"): p for p in (read_json(path("data", "picks", "real_picks.json"), []) or [])}
    fin, cl = finals(), closes()
    fees = books()[3] or {}
    out = []
    for pid, r in rows.items():
        p = picks.get(pid) or {}
        lg = p.get("sport")
        f = (fin.get(lg) or {}).get(str(p.get("espnId") or ""))
        if not f:
            continue
        swapped = match_game(r["home"], r["away"], parse_ts(r["commence_utc"]), [{"home": f["home"], "away": f["away"], "start": parse_ts(f["start_utc"])}])[1]
        res = {}
        for k in ("morning", "now"):
            pt, pr = num(r[f"{k}_point"]), num(r[f"{k}_price"])
            if pr is None:
                continue
            c = {"side": r["side"], "market": r["market"], "point": pt, "league": lg, "sport": lg, "price": pr}
            won, wt = grade_one(c, f, swapped)
            fee = fees.get(r[f"{k}_book"])
            res[k] = {"won": won, "profit": 0.0 if won is None else wt * ((eff_dec(pr, fee) - 1) if won else -1),
                      "clv": clv_of(c, cl.get((lg, f["espn_id"])), fee) if not swapped else None}
        if "morning" in res and "now" in res:
            out.append({"id": pid, "date": r["date"], "verdict": r["verdict"], **{f"{k}_{x}": v for k in res for x, v in res[k].items()}})

    def tot(sel, key):
        xs = [o for o in out if sel(o)]
        return {"n": len(xs), "units": round(sum(o[key] for o in xs), 2)}
    rec = {"builtAt": now.isoformat(timespec="minutes"), "picks": len(out),
           "betAllAtMorning": tot(lambda o: True, "morning_profit"),
           "followVerdicts": tot(lambda o: o["verdict"] != "SKIP", "now_profit"),
           "skippedWouldHave": tot(lambda o: o["verdict"] == "SKIP", "now_profit"),
           "byVerdict": {v: {"n": sum(1 for o in out if o["verdict"] == v),
                             "morningUnits": round(sum(o["morning_profit"] for o in out if o["verdict"] == v), 2),
                             "pregameUnits": round(sum(o["now_profit"] for o in out if o["verdict"] == v), 2)}
                         for v in ("BET NOW", "STILL GOOD", "SMALLER STAKE", "SKIP")},
           "note": "Does waiting for the pre-game check help? followVerdicts = skip SKIP picks and bet the rest at the pre-game best price; "
                   "betAllAtMorning = every pick at the morning best price. Needs 100+ picks before it means much."}
    write_json(path("data", "site", "pregame_record.json"), rec)
    print(f"pre-game record: {len(out)} picks; morning {rec['betAllAtMorning']['units']}u, follow verdicts {rec['followVerdicts']['units']}u")
    return rec


if __name__ == "__main__":
    if "--plan" in sys.argv:
        todo, _ = plan()
        print(",".join(todo))
    elif "--grade" in sys.argv:
        grade()
    else:
        f = sys.argv[sys.argv.index("--picks") + 1] if "--picks" in sys.argv else None
        report(f)
