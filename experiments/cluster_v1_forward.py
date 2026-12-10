"""H21: forward test of the frozen college basketball 'over' clusters (frozen 2026-12-10).

The k=10 k-means model from experiments/cluster_v1.py (fitted on 2015-16 to 2022-23) is frozen in
experiments/cluster_v1_frozen.json. This script rebuilds this season's pre-game features from our own feeds
(the ESPN odds backfill for November, then data/game_lines closes and data/results scores), assigns every
game to its nearest frozen cluster, and grades Over-at-the-close bets on clusters 0, 8 and 9 for games from
the freeze date on. Nothing here is refitted.

Writes data/site/cluster_v1_forward.json. Run from anywhere: python3 experiments/cluster_v1_forward.py
H21 bar: 300+ graded forward bets, 52.4%+ (break-even at -110) and above the over rate of all eligible games.
"""
import csv, glob, json, os
from datetime import datetime, timedelta, timezone
import numpy as np

R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda *a: os.path.join(R, *a)
FZ = json.load(open(P("experiments", "cluster_v1_frozen.json")))
FREEZE = FZ["frozenOn"]
SEASON, SEASON_START = "2026-27", datetime(2026, 11, 1)
MU, SD, C = np.array(FZ["mean"]), np.array(FZ["std"]), np.array(FZ["centers_std"])
OVER = set(FZ["overClusters"])


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def local_date(start_utc):
    t = datetime.fromisoformat(start_utc.replace("Z", "+00:00")).astimezone(timezone.utc) - timedelta(hours=5)
    return t.strftime("%Y-%m-%d")


def load_games():
    games = {}
    bf = P("data", "history", "backfill", "cbb_games.csv")
    if os.path.exists(bf):
        for r in csv.DictReader(open(bf)):
            if r["season"] != SEASON:
                continue
            games[r["espn_id"]] = dict(id=r["espn_id"], start=r["start_utc"], home=r["home"], away=r["away"],
                                       neu=r["neutral"] == "True", spr=f(r["close_home_spread"]), tot=f(r["close_total"]),
                                       hs=f(r["home_score"]), as_=f(r["away_score"]), src="backfill")
    res = {}
    for fn in sorted(glob.glob(P("data", "results", "*.csv"))):
        if os.path.basename(fn) < "2026-11-01":
            continue
        for r in csv.DictReader(open(fn)):
            if r["league"] == "cbb":
                res[r["espn_id"]] = r
    for fn in sorted(glob.glob(P("data", "game_lines", "*.csv"))):
        if os.path.basename(fn).startswith("_"):
            continue
        for r in csv.DictReader(open(fn)):
            if r["league"] != "cbb":
                continue
            x = res.get(r["espn_id"], {})
            done = x.get("completed") == "True"
            g = games.get(r["espn_id"], {})
            g.update(id=r["espn_id"], start=r["start_utc"], home=r["home"], away=r["away"],
                     neu=(x.get("neutral") == "True") if x else g.get("neu", False),
                     spr=f(r["close_home_spread"]) if f(r["close_home_spread"]) is not None else g.get("spr"),
                     tot=f(r["close_total"]) if f(r["close_total"]) is not None else g.get("tot"),
                     closeMin=f(r.get("minutes_before_start")),
                     hs=f(x.get("home_score")) if done else g.get("hs"), as_=f(x.get("away_score")) if done else g.get("as_"),
                     src="game_lines")
            games[r["espn_id"]] = g
    return sorted((g for g in games.values() if g.get("start")), key=lambda g: g["start"])


def main():
    games = load_games()
    state, rows = {}, []
    for g in games:
        d = local_date(g["start"])
        hs_, as_ = state.get(g["home"], dict(n=0, m=0.0, c=0.0, last=None)), state.get(g["away"], dict(n=0, m=0.0, c=0.0, last=None))
        lined = g.get("spr") is not None and g.get("tot") is not None
        final = g.get("hs") is not None and g.get("as_") is not None
        if lined and hs_["n"] >= 5 and as_["n"] >= 5:
            day = (datetime.strptime(d, "%Y-%m-%d") - SEASON_START).days
            rest = lambda s: min((datetime.strptime(d, "%Y-%m-%d") - s["last"]).days, 10) if s["last"] else 10
            hm, am = hs_["m"] / hs_["n"], as_["m"] / as_["n"]
            x = np.array([g["spr"], g["tot"], float(g["neu"]), day, hs_["n"], hm, hs_["c"] / hs_["n"], rest(hs_),
                          as_["n"], am, as_["c"] / as_["n"], rest(as_), (hm - am) + g["spr"]])
            cl = int(np.argmin(((C - (x - MU) / SD) ** 2).sum(axis=1)))
            row = dict(date=d, espnId=g["id"], game=f"{g['away']} at {g['home']}", homeSpread=g["spr"], total=g["tot"],
                       cluster=cl, bet=cl in OVER, closeMinutesBefore=g.get("closeMin"), forward=d >= FREEZE)
            if final:
                pts = g["hs"] + g["as_"]
                row.update(final=f"{g['away']} {int(g['as_'])}, {g['home']} {int(g['hs'])}", points=pts,
                           result="over" if pts > g["tot"] else "under" if pts < g["tot"] else "push")
            else:
                row["result"] = "pending"
            rows.append(row)
        if lined and final:  # season-to-date state counts lined games only, as in the history it was fitted on
            mg = g["hs"] - g["as_"]
            for team, s, m, c in ((g["home"], hs_, mg, mg + g["spr"]), (g["away"], as_, -mg, -(mg + g["spr"]))):
                state[team] = dict(n=s["n"] + 1, m=s["m"] + m, c=s["c"] + c,
                                   last=datetime.strptime(d, "%Y-%m-%d"))

    def rec(rs):
        w = sum(r["result"] == "over" for r in rs); l = sum(r["result"] == "under" for r in rs)
        p = sum(r["result"] == "push" for r in rs); n = w + l
        return dict(graded=n, wins=w, losses=l, pushes=p, rate=round(w / n, 4) if n else None,
                    unitsAt110=round(w * 100 / 110 - l, 2), pending=sum(r["result"] == "pending" for r in rs))

    fwd = [r for r in rows if r["forward"]]
    bets = [r for r in fwd if r["bet"]]
    rb, base = rec(bets), rec(fwd)
    status = "collecting"
    if rb["graded"] >= 300:
        status = "pass" if rb["rate"] >= 0.524 and rb["rate"] > (base["rate"] or 0) else "fail"
    out = dict(builtAt=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), hypothesis="H21", frozenOn=FREEZE,
               overClusters=sorted(OVER), bar="300+ graded forward bets, 52.4%+ and above the eligible-game over rate",
               status=status, record=rb, eligibleOverRate=base,
               note="Closes come from our feeds; many are morning lines, not true closes (see closeMinutesBefore).",
               preFreezeNotCounted=rec([r for r in rows if not r["forward"] and r["bet"]]),
               upcoming=[r for r in bets if r["result"] == "pending"][-40:], bets=bets)
    os.makedirs(P("data", "site"), exist_ok=True)
    json.dump(out, open(P("data", "site", "cluster_v1_forward.json"), "w"), indent=1)
    print(f"H21 {status}: forward bets {rb}, eligible over rate {base['rate']}, pre-freeze (not counted) {out['preFreezeNotCounted']}")


if __name__ == "__main__":
    main()
