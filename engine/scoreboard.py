"""Market scoreboard: every model and pick track scored against the market's no-vig line.

For each graded bet we know three things:
  p  the track's own probability that its side wins (estCover for real and practice picks,
     Phi(edge / sigma) for the college basketball models),
  q  the market's no-vig probability for the same side at the price taken,
  y  whether it won (pushes and voids are left out of the probability scores).
Scores per track:
  logLoss vs marketLogLoss on the same bets; skill = marketLogLoss - logLoss (positive = the track's
  probabilities beat the market's; negative = the market was the better forecaster),
  brier, and closing-line value: points (spreads and totals), share that beat the close, and CLV as
  probability (points x the cover-probability slope at the line, phi(0) / sigma for the sport).

The college basketball models are also scored on EVERY game on the morning board (data/model_board),
not only the games they bet, which is the fairest test of a fair line: the champion (cbb-ratings-v1)
and the market-blended challenger (cbb-blend-v1) on the same games.

Market price: both sides from the odds snapshot when the pick has them (model picks and the board);
otherwise the price taken with a standard two-way margin removed (MARGIN), marked "assumed".
Writes data/site/scoreboard.json. Usage: python engine/scoreboard.py
"""
import glob
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, read_json, write_json, now_utc, parse_ts, implied, units, spread_clv  # noqa: E402
from common import load_snapshot_rows, snapshot_events, pick_book_line  # noqa: E402
from blend import SIGMA, cover_prob, log_loss, brier, no_vig  # noqa: E402
from grade import load_results  # noqa: E402
from game_lines import load_game_lines, close_for  # noqa: E402

MARGIN = 0.045          # typical two-way overround at US books (-110/-110 is 4.8%)
POINT_TYPES = {"spread", "total", "handicap"}
CENTS_TYPES = {"moneyline", "puckline"}
SLOPE = {k: 1 / (math.sqrt(2 * math.pi) * v) for k, v in SIGMA.items()}   # cover probability per point at the line


def market_prob(odds, opp_odds=None):
    """(no-vig probability of our side, source)."""
    if odds in (None, ""):
        return None, None
    if opp_odds not in (None, ""):
        return no_vig(odds, opp_odds), "snapshot"
    return min(0.99, implied(odds) / (1 + MARGIN)), "assumed"


def clv_prob(item):
    """CLV as a change in cover probability, for point bets; None otherwise."""
    if item.get("betType") in POINT_TYPES and isinstance(item.get("clv"), (int, float)):
        return item["clv"] * SLOPE.get(item.get("sport"), SLOPE["cbb"])
    return None


def score(items):
    """items: dicts with result, odds, p (or None), q (or None), clv, betType, sport, qSource."""
    g = [x for x in items if x.get("result") in ("win", "loss", "push")]
    w = sum(x["result"] == "win" for x in g)
    l = sum(x["result"] == "loss" for x in g)
    out = {"graded": len(g), "w": w, "l": l, "p": len(g) - w - l, "hit": round(w / (w + l), 3) if w + l else None,
           "units": round(sum(units(x["result"], x.get("odds") or -110) for x in g), 2),
           "pending": sum(x.get("result") == "pending" for x in items)}
    s = [x for x in g if x["result"] != "push" and x.get("p") is not None and x.get("q") is not None]
    y = [x["result"] == "win" for x in s]
    if s:
        ll, mll = log_loss(y, [x["p"] for x in s]), log_loss(y, [x["q"] for x in s])
        out.update({"scored": len(s), "logLoss": round(ll, 4), "marketLogLoss": round(mll, 4), "skill": round(mll - ll, 4),
                    "brier": round(brier(y, [x["p"] for x in s]), 4), "marketBrier": round(brier(y, [x["q"] for x in s]), 4),
                    "avgSaid": round(sum(x["p"] for x in s) / len(s), 3), "avgMarket": round(sum(x["q"] for x in s) / len(s), 3),
                    "marketFrom": {k: sum(x.get("qSource") == k for x in s) for k in ("snapshot", "assumed")}})
    else:
        out.update({"scored": 0, "logLoss": None, "marketLogLoss": None, "skill": None})
    pts = [x for x in g if x.get("betType") in POINT_TYPES and isinstance(x.get("clv"), (int, float))]
    cents = [x for x in g if x.get("betType") in CENTS_TYPES and isinstance(x.get("clv"), (int, float))]
    cp = [clv_prob(x) for x in pts]
    out["clv"] = {"n": len(pts), "avgPts": round(sum(x["clv"] for x in pts) / len(pts), 2) if pts else None,
                  "beatClose": round(sum(x["clv"] > 0 for x in pts) / len(pts), 3) if pts else None,
                  "avgProb": round(sum(cp) / len(cp), 4) if cp else None,
                  "centsN": len(cents), "avgCents": round(sum(x["clv"] for x in cents) / len(cents), 1) if cents else None}
    return out


def calibration(items, bins=((0, .5), (.5, .53), (.53, .56), (.56, .6), (.6, .7), (.7, 1.01))):
    s = [x for x in items if x.get("result") in ("win", "loss") and x.get("p") is not None]
    out = []
    for lo, hi in bins:
        b = [x for x in s if lo <= x["p"] < hi]
        if b:
            out.append({"bin": f"{lo:.0%}-{min(hi, 1):.0%}", "n": len(b), "said": round(sum(x["p"] for x in b) / len(b), 3),
                        "hit": round(sum(x["result"] == "win" for x in b) / len(b), 3)})
    return out


def pick_items(picks):
    """Real, practice or scout picks -> scoring items."""
    out = []
    for p in picks:
        if p.get("result") in (None, "nobet", "void"):
            continue
        q, src = market_prob(p.get("odds"), p.get("oppOdds"))
        est = p.get("estCover")
        out.append({"result": p["result"], "odds": p.get("odds"), "p": float(est) if isinstance(est, (int, float)) else None,
                    "q": q, "qSource": src, "clv": p.get("clv"), "betType": p.get("betType"), "sport": p.get("sport"),
                    "date": p.get("date")})
    return out


def model_pick_items(picks):
    out = []
    for p in picks:
        if p.get("result") in (None, "void"):
            continue
        q, src = market_prob(p.get("odds"), p.get("oppOdds"))
        out.append({"result": p["result"], "odds": p.get("odds"), "p": p.get("prob"), "q": q, "qSource": src,
                    "clv": p.get("clv"), "betType": p.get("betType", "spread"), "sport": p.get("sport", "cbb"), "date": p.get("date")})
    return out


def pro_board_items(boards, results, glines, sport, model):
    """Score one NBA or NHL model on every game of its morning board: its side of each game (the side its
    probability favours against the market), its probability against the no-vig price, CLV from game_lines."""
    first = {}
    for r in sorted(boards, key=lambda r: r.get("snapshotUtc", "")):
        if r.get("sport") == sport:
            first.setdefault(str(r["espnId"]), r)
    out = []
    for gid, r in first.items():
        res = results.get(gid)
        if not res or res.get("completed") not in (True, "True") or res.get("home_score") in ("", None):
            continue
        hm = int(float(res["home_score"])) - int(float(res["away_score"]))
        hpr, apr = r.get("homePrice"), r.get("awayPrice")
        if hpr is None or apr is None:
            continue
        if sport == "nba":
            edge = r.get("rawEdge") if model == "raw" else r.get("blendEdge")
            if edge in (None, 0):
                continue
            home = edge > 0
            cover = hm + r["postedHomeSpread"]
            result = "push" if cover == 0 else ("win" if (cover > 0) == home else "loss")
            p = SIGMA_PHI(abs(edge), r.get("sigma") or SIGMA["nba"])
            close = close_for(glines or {}, f"nba|{gid}", "home" if home else "away")
            line = r["postedHomeSpread"] if home else -r["postedHomeSpread"]
            clv = spread_clv(line, close) if close is not None else None
            bt = "spread"
        else:
            ph = r.get("pHomeModel") if model == "raw" else r.get("pHomeBlend")
            if ph is None:
                continue
            q_home = r.get("qHome")
            home = ph >= q_home
            result = "win" if (hm > 0) == home else "loss"
            p = ph if home else 1 - ph
            row = (glines or {}).get(f"nhl|{gid}") or {}
            v = row.get("close_home_ml" if home else "close_away_ml")
            from grade import ml_clv
            clv = ml_clv(hpr if home else apr, int(float(v))) if v not in (None, "") else None
            bt = "moneyline"
        odds, opp = (hpr, apr) if home else (apr, hpr)
        q, src = market_prob(odds, opp)
        out.append({"result": result, "odds": odds, "p": float(p), "q": q, "qSource": src, "clv": clv,
                    "betType": bt, "sport": sport, "date": r["date"]})
    return out


def SIGMA_PHI(edge, sigma):
    return cover_prob(edge, sigma)


def board_items(boards, results, events, model, glines=None):
    """Score one model on every board game: it 'bets' its side of every game it has a view on.
    boards: list of board rows (first appearance per game is used). model: 'raw' or 'blend'."""
    first = {}
    for r in sorted(boards, key=lambda r: r.get("snapshotUtc", "")):
        first.setdefault(r["espnId"], r)
    out = []
    for gid, r in first.items():
        edge = r.get("edge") if model == "raw" else r.get("blendEdge")
        if edge in (None, 0):
            continue
        res = results.get(str(gid))
        if not res or res.get("completed") not in (True, "True") or res.get("home_score") in ("", None):
            continue
        home = edge > 0
        hp = r["postedHomeSpread"]
        margin = int(float(res["home_score"])) - int(float(res["away_score"]))
        v = margin + hp if home else -(margin + hp)
        result = "win" if v > 0 else "loss" if v < 0 else "push"
        sigma = r.get("sigma") or SIGMA["cbb"]
        p = r.get("prob") if model == "raw" else r.get("blendProb")
        if p is None:   # boards written before the challenger existed
            p = cover_prob(abs(edge), sigma)
        hpr, apr = r.get("homePrice"), r.get("awayPrice")
        odds, opp = (hpr, apr) if home else (apr, hpr)
        q, src = market_prob(odds if odds is not None else -110, opp)
        clv = None
        side = "home" if home else "away"
        close = close_for(glines or {}, f"cbb|{gid}", side)
        if close is not None:
            clv = spread_clv(hp if home else -hp, close)
        e = events.get(r.get("oddsEventId"))
        if e and clv is None:
            start = parse_ts(r["start"]) if r.get("start") else e["start"]
            snap = pick_book_line(e["snaps"], (r.get("book"), "draftkings", "fanduel"), before=start)
            names = [e["home"], e["away"]]
            if snap and all(n in snap[2] for n in names) and snap[0] > parse_ts(r["snapshotUtc"]):
                hname = r.get("homeOddsName")
                if not hname:   # older boards: the odds outcome whose point at pick time was postedHomeSpread
                    pick_snap = next((s for s in e["snaps"] if s[0] == parse_ts(r["snapshotUtc"]) and s[1] == r.get("book")), None)
                    hits = [n for n in names if pick_snap and pick_snap[2].get(n, (None,))[0] == hp]
                    hname = hits[0] if len(hits) == 1 else None
                if hname:
                    hc = snap[2][hname][0]
                    if hc is not None:
                        clv = spread_clv(hp, hc) if home else spread_clv(-hp, -hc)
        out.append({"result": result, "odds": odds if odds is not None else -110, "p": float(p), "q": q, "qSource": src,
                    "clv": clv, "betType": "spread", "sport": "cbb", "date": r["date"]})
    return out


def track(tid, label, kind, items, note):
    return {"id": tid, "label": label, "kind": kind, **score(items), "calibration": calibration(items), "note": note}


NOTES_PRO = {"nba-ratings-v1": "Spread bets at |edge| >= 3 points.", "nba-blend-v1": "Spread bets at 53.4%+ cover probability.",
             "nhl-ratings-v1": "Moneyline bets 3+ points over break-even.", "nhl-blend-v1": "Moneyline bets 1+ point over break-even."}


def build(real, practice, model_picks, boards, results, events, backtest, now, glines=None, pro_boards=None, pro_results=None,
          pro_backtest=None):
    scout = [p for p in practice if p.get("src") == "scout"]
    prac = [p for p in practice if p.get("src") != "scout"]
    champ = [p for p in model_picks if p.get("model", "cbb-ratings-v1") == "cbb-ratings-v1"]
    chall = [p for p in model_picks if p.get("model") == "cbb-blend-v1"]
    by_model = lambda m: [p for p in model_picks if p.get("model") == m]  # noqa: E731
    tracks = [
        track("real", "Real picks", "picks", pick_items(real), "The 5 a day. Probability = estCover."),
        track("practice", "Practice picks", "picks", pick_items(prac), "Shadow bets, never placed. Probability = estCover."),
        track("model-board-raw", "CBB ratings model, every game", "board", board_items(boards, results, events, "raw", glines),
              "Champion cbb-ratings-v1 on every game on the morning board, its side of each. Probability = Phi(edge / sigma)."),
        track("model-board-blend", "CBB market blend, every game", "board", board_items(boards, results, events, "blend", glines),
              "Challenger cbb-blend-v1 on the same games: w x model + (1 - w) x posted line."),
        track("model-picks-raw", "CBB ratings model, its bets", "picks", model_pick_items(champ), "Model-only picks at |edge| >= 3."),
        track("model-picks-blend", "CBB market blend, its bets", "picks", model_pick_items(chall), "Challenger picks at cover 53.4%+."),
    ]
    pro_res = pro_results or {}
    for sport, lab in (("nba", "NBA"), ("nhl", "NHL")):
        for kind, name, note in (("raw", "ratings model", "Champion " + sport + "-ratings-v1"),
                                 ("blend", "market blend", "Challenger " + sport + "-blend-v1")):
            tracks.append(track(f"{sport}-board-{kind}", f"{lab} {name}, every game", "board",
                                pro_board_items(pro_boards or [], pro_res.get(sport, {}), glines, sport, kind),
                                f"{note} on every game on the morning board, its side of each."))
        for kind, mid in (("raw", f"{sport}-ratings-v1"), ("blend", f"{sport}-blend-v1")):
            tracks.append(track(f"{sport}-picks-{kind}", f"{lab} {'ratings model' if kind == 'raw' else 'market blend'}, its bets",
                                "picks", model_pick_items(by_model(mid)), NOTES_PRO[mid]))
    if scout:
        tracks.append(track("scout", "Scout leans (Muse)", "picks", pick_items(scout), "No probability given; CLV and record only."))
    by_sport = {}
    for sp in sorted({p.get("sport") for p in real + prac if p.get("sport")}):
        by_sport[sp] = {"real": score(pick_items([p for p in real if p.get("sport") == sp])),
                        "practice": score(pick_items([p for p in prac if p.get("sport") == sp]))}
    out = {
        "updated": now.isoformat(timespec="minutes"),
        "about": (__doc__.split("Writes data/site")[0]).strip(),
        "reading": "skill > 0 means the track's probabilities beat the market's no-vig line on the same bets. "
                   "A track that only says 50% scores the same as the market. Small samples swing a lot: "
                   "about 400 scored bets are needed before a skill of +0.005 means much.",
        "tracks": tracks,
        "bySport": by_sport,
    }
    if backtest:
        pooled = backtest.get("pooled", {})
        out["backtest"] = {"source": "experiments/blend_v1_results.json", "lines": "closing spreads (Covers), -110 assumed",
                           "testSeasons": pooled.get("testSeasons"), "games": pooled.get("games"),
                           "logLoss": pooled.get("logLoss"), "calibration": pooled.get("calibration"),
                           "rawModelBets": pooled.get("rawModelBets"), "blendBets": pooled.get("blendBets"),
                           "live": backtest.get("live")}
    if pro_backtest:
        out["proBacktest"] = {sp: {"testSeasons": pro_backtest[sp]["pooled"]["testSeasons"], "games": pro_backtest[sp]["pooled"]["games"],
                                   "logLoss": pro_backtest[sp]["pooled"]["logLoss"], "rawModelBets": pro_backtest[sp]["pooled"]["rawModelBets"],
                                   "blendBets": pro_backtest[sp]["pooled"]["blendBets"]}
                              for sp in ("nba", "nhl") if sp in pro_backtest}
    return out


def main():
    now = now_utc()
    real = read_json(path("data", "picks", "real_picks.json"), []) or []
    practice = read_json(path("data", "picks", "practice_picks.json"), []) or []
    mp = []
    for f in sorted(glob.glob(path("data", "model_picks", "????-??.json"))):
        mp += read_json(f, []) or []
    boards = []
    for f in sorted(glob.glob(path("data", "model_board", "*.json"))):
        b = read_json(f, {}) or {}
        boards += b.get("games", [])
    results = load_results("cbb")
    events = snapshot_events(load_snapshot_rows("basketball_ncaab"), "spreads")
    backtest = read_json(path("experiments", "blend_v1_results.json"), None)
    pro_boards = []
    for f in sorted(glob.glob(path("data", "model_board", "pro", "*.json"))):
        pro_boards += (read_json(f, {}) or {}).get("games", [])
    pro_results = {lg: load_results(lg) for lg in ("nba", "nhl")}
    sb = build(real, practice, mp, boards, results, events, backtest, now, load_game_lines(), pro_boards, pro_results,
               read_json(path("experiments", "pro_v1_results.json"), None))
    write_json(path("data", "site", "scoreboard.json"), sb)
    for t in sb["tracks"]:
        print(f"{t['label']:32s} graded {t['graded']:4d} scored {t['scored']:4d} logLoss {t['logLoss']} market {t['marketLogLoss']} "
              f"skill {t['skill']} clv {t['clv']['avgPts']} ({t['clv']['n']})")
    try:                                                 # the model league reads the same graded files
        import model_league
        model_league.run()
    except Exception as e:  # noqa: BLE001
        print("model league failed:", e)


if __name__ == "__main__":
    main()
