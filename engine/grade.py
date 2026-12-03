"""Grade model-only picks from saved results and odds snapshots, then write the record files.

For each pending pick whose game is over: result from data/results/*.csv (matched by ESPN id), closing line
from the last odds snapshot before tip-off (same book when possible), CLV from our side.
Writes data/model_picks/<YYYY-MM>.json back, plus data/model_picks/summary.json and
data/picks/model_picks.json (flat copy for the website).
"""
import csv
import datetime as dt
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (path, read_json, write_json, now_utc, parse_ts, grade_spread, units, spread_clv,  # noqa: E402
                    load_snapshot_rows, snapshot_events, pick_book_line)
from game_lines import load_game_lines, close_for  # noqa: E402

VOID_STATUSES = {"STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_CANCELLED", "STATUS_FORFEIT", "STATUS_SUSPENDED"}


def load_results(league):
    res = {}
    for f in sorted(glob.glob(path("data", "results", "*.csv"))):
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                if r["league"] == league:
                    res[str(r["espn_id"])] = r
    return res


def cents(odds):
    """American odds on a 'cents' scale centred on even money: -120 -> -20, +130 -> 30, -100/+100 -> 0."""
    o = float(odds)
    return o - 100 if o >= 100 else o + 100


def ml_clv(pick_odds, close_odds):
    """Moneyline CLV in cents from our side: took -120, closed -130 -> +10; took +150, closed +130 -> +20."""
    return round(cents(pick_odds) - cents(close_odds), 1)


def grade_pick(p, r, close_line):
    """Pure grading step (tested in tests/). r: results row. close_line: our side's closing points (spread)
    or our side's closing price (moneyline), or None."""
    if r["status"] in VOID_STATUSES:
        return {**p, "result": "void", "units": 0.0, "final": r["status"]}
    if r["completed"] not in (True, "True") or r["home_score"] in ("", None):
        return p
    hs, as_ = int(float(r["home_score"])), int(float(r["away_score"]))
    side_margin = hs - as_ if p["side"] == "home" else as_ - hs
    if p.get("betType") == "moneyline":
        result = "win" if side_margin > 0 else "loss" if side_margin < 0 else "push"
        out = {**p, "result": result, "margin": side_margin, "units": units(result, p["odds"]),
               "final": f"{r['away']} {as_}, {r['home']} {hs}"}
        if close_line is not None:
            out["closeLine"] = close_line
            out["clv"] = ml_clv(p["odds"], close_line)
        return out
    result = grade_spread(side_margin, p["line"])
    out = {**p, "result": result, "margin": side_margin, "units": units(result, p["odds"]),
           "final": f"{r['away']} {as_}, {r['home']} {hs}"}
    if close_line is not None:
        out["closeLine"] = close_line
        out["clv"] = spread_clv(p["line"], close_line)
    return out


def record(ps):
    g = [p for p in ps if p["result"] in ("win", "loss", "push")]
    w = sum(p["result"] == "win" for p in g)
    l = sum(p["result"] == "loss" for p in g)
    c = [p["clv"] for p in g if isinstance(p.get("clv"), (int, float))]
    return {"w": w, "l": l, "p": len(g) - w - l, "n": len(g), "units": round(sum(p["units"] or 0 for p in g), 2),
            "hit": round(w / (w + l), 3) if w + l else None, "avgClv": round(sum(c) / len(c), 2) if c else None,
            "clvN": len(c), "pending": sum(p["result"] == "pending" for p in ps)}


CHAMPION = "cbb-ratings-v1"
NOTES = {
    "cbb-ratings-v1": "Champion: every pick the ratings model makes at |edge| >= 3 points, no human or AI judgment.",
    "cbb-blend-v1": "Challenger: the model blended with the posted line (sports/cbb/blend_params.json); bets when its cover "
                    "probability is 53.4%+. Promoted only if it beats the champion on unseen games and on closing-line value.",
    "nba-ratings-v1": "NBA champion: margin ratings, spread bets at |edge| >= 3 points.",
    "nba-blend-v1": "NBA challenger: ratings blended with the posted spread; bets at 53.4%+ cover probability.",
    "nhl-ratings-v1": "NHL champion: margin ratings, moneyline bets when the model beats the break-even by 3+ points.",
    "nhl-blend-v1": "NHL challenger: ratings blended with the no-vig moneyline; bets when it beats the break-even by 1+ point.",
}
CHAMPIONS = {"cbb": "cbb-ratings-v1", "nba": "nba-ratings-v1", "nhl": "nhl-ratings-v1"}


def model_summary(ps, bands):
    return {"all": record(ps),
            "byHorizon": {h: record([p for p in ps if p.get("horizon") == h]) for h in ("same-day", "early-line")},
            "byEdge": {k: record([p for p in ps if f(p["edge"])]) for k, f in bands.items()}}


def summarize(allp, now):
    """Top level stays the champion's record (older readers use it); every model is under "models"."""
    raw_bands = {"3-5": lambda e: 3 <= abs(e) < 5, "5-7": lambda e: 5 <= abs(e) < 7, "7+": lambda e: abs(e) >= 7}
    blend_bands = {"0-1": lambda e: abs(e) < 1, "1-2": lambda e: 1 <= abs(e) < 2, "2+": lambda e: abs(e) >= 2}
    ml_bands = {"<3%": lambda e: abs(e) < 0.03, "3-5%": lambda e: 0.03 <= abs(e) < 0.05, "5%+": lambda e: abs(e) >= 0.05}
    ids = sorted({p.get("model", CHAMPION) for p in allp} | set(NOTES), key=lambda m: (m[:3], "blend" in m, m))
    models = {}
    for m in ids:
        ps = [p for p in allp if p.get("model", CHAMPION) == m]
        bands = ml_bands if m.startswith("nhl") else blend_bands if "blend" in m else raw_bands
        models[m] = {**model_summary(ps, bands), "note": NOTES.get(m, ""), "sport": m[:3],
                     "role": "champion" if m in CHAMPIONS.values() else "challenger"}
    champ = models[CHAMPION]
    return {"model": CHAMPION, "updated": now.isoformat(timespec="minutes"), **{k: champ[k] for k in ("all", "byHorizon", "byEdge")},
            "note": champ["note"], "models": models}


def main(now=None):
    now = now or now_utc()
    files = sorted(glob.glob(path("data", "model_picks", "????-??.json")))
    res = {lg: load_results(lg) for lg in ("cbb", "nba", "nhl")}
    ev = snapshot_events(load_snapshot_rows("basketball_ncaab"), "spreads")
    glines = load_game_lines()
    graded = 0
    allp = []
    for f in files:
        ps = read_json(f, [])
        out = []
        for p in ps:
            if p["result"] == "pending" and parse_ts(p["start"]) < now - dt.timedelta(hours=3):
                sport = p.get("sport", "cbb")
                r = res.get(sport, {}).get(str(p["espnId"]))
                if r:
                    # Close: data/game_lines first (hourly ESPN check + paid snapshots, the last number before
                    # tip-off), else the last paid snapshot before the start (college basketball spreads).
                    gk = f"{sport}|{p['espnId']}"
                    if p.get("betType") == "moneyline":
                        row = glines.get(gk) or {}
                        v = row.get("close_home_ml" if p["side"] == "home" else "close_away_ml")
                        close = int(float(v)) if v not in (None, "") else None
                    else:
                        close = close_for(glines, gk, p["side"])
                    src = "game_lines" if close is not None else None
                    e = ev.get(p["oddsEventId"]) if sport == "cbb" else None
                    if close is None and e:
                        books = (p["book"], "draftkings", "fanduel")
                        snap = pick_book_line(e["snaps"], books, before=parse_ts(p["start"]))
                        if snap and p.get("oddsTeam") in snap[2]:
                            close = snap[2][p["oddsTeam"]][0]
                            src = f"snapshot {snap[0].isoformat(timespec='minutes')} {snap[1]}"
                    if src:
                        p = {**p, "closeSource": src}
                    newp = grade_pick(p, r, close)
                    if newp["result"] != "pending":
                        graded += 1
                    p = newp
            out.append(p)
        write_json(f, out)
        allp += out
    allp.sort(key=lambda p: (p["date"], p["id"]))
    summary = summarize(allp, now)
    write_json(path("data", "model_picks", "summary.json"), summary)
    write_json(path("data", "picks", "model_picks.json"), allp)
    print(f"graded {graded}; model-only record {summary['all']}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--now", help="pretend it is this UTC time (testing)")
    a = ap.parse_args()
    main(parse_ts(a.now) if a.now else None)
