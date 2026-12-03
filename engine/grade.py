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


def grade_pick(p, r, close_line):
    """Pure grading step (tested in tests/). r: results row. close_line: our side's closing points or None."""
    if r["status"] in VOID_STATUSES:
        return {**p, "result": "void", "units": 0.0, "final": r["status"]}
    if r["completed"] not in (True, "True") or r["home_score"] in ("", None):
        return p
    hs, as_ = int(float(r["home_score"])), int(float(r["away_score"]))
    side_margin = hs - as_ if p["side"] == "home" else as_ - hs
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
}


def model_summary(ps, bands):
    return {"all": record(ps),
            "byHorizon": {h: record([p for p in ps if p.get("horizon") == h]) for h in ("same-day", "early-line")},
            "byEdge": {k: record([p for p in ps if f(p["edge"])]) for k, f in bands.items()}}


def summarize(allp, now):
    """Top level stays the champion's record (older readers use it); every model is under "models"."""
    raw_bands = {"3-5": lambda e: 3 <= abs(e) < 5, "5-7": lambda e: 5 <= abs(e) < 7, "7+": lambda e: abs(e) >= 7}
    blend_bands = {"0-1": lambda e: abs(e) < 1, "1-2": lambda e: 1 <= abs(e) < 2, "2+": lambda e: abs(e) >= 2}
    ids = sorted({p.get("model", CHAMPION) for p in allp} | set(NOTES), key=lambda m: (m != CHAMPION, m))
    models = {}
    for m in ids:
        ps = [p for p in allp if p.get("model", CHAMPION) == m]
        models[m] = {**model_summary(ps, raw_bands if m == CHAMPION else blend_bands), "note": NOTES.get(m, "")}
    champ = models[CHAMPION]
    return {"model": CHAMPION, "updated": now.isoformat(timespec="minutes"), **{k: champ[k] for k in ("all", "byHorizon", "byEdge")},
            "note": champ["note"], "models": models}


def main():
    now = now_utc()
    files = sorted(glob.glob(path("data", "model_picks", "????-??.json")))
    res = load_results("cbb")
    ev = snapshot_events(load_snapshot_rows("basketball_ncaab"), "spreads")
    glines = load_game_lines()
    graded = 0
    allp = []
    for f in files:
        ps = read_json(f, [])
        out = []
        for p in ps:
            if p["result"] == "pending" and parse_ts(p["start"]) < now - dt.timedelta(hours=3):
                r = res.get(str(p["espnId"]))
                if r:
                    # Close: data/game_lines first (hourly ESPN check + paid snapshots, the last number before
                    # tip-off), else the last paid snapshot before the start.
                    close = close_for(glines, f"cbb|{p['espnId']}", p["side"])
                    src = "game_lines" if close is not None else None
                    e = ev.get(p["oddsEventId"])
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
    main()
