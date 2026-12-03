"""NBA and NHL ratings models plus market blends: walk-forward test (pro v1).

Data: data/history/nba.json (closing spreads 2007-08 to 2025-26) and nhl.json (closing moneylines 2007-08
to 2021-22). Every game is predicted from a fit on games before its date only (sports/pro/ratings.py), with
last season's final ratings, shrunk, as the starting point.

1. Settings (recency half-life, ridge strength, how much of last season to keep) are chosen on the
   TUNE seasons by how well they predict results (not the market), then frozen.
2. For every later season, the spread of outcomes (sigma) and the market-blend weight are fitted on the
   seasons before it only (Oct-Dec and Jan on separately), and the season is scored once:
   NBA  fair spread vs the closing spread: margin squared error, cover log loss, bets at -110.
   NHL  home-win probability vs the closing moneyline's no-vig probability: log loss, bets at the real price.
3. The live settings (sports/pro/params.json) are fitted on every season.

Usage: python -I experiments/pro_v1.py   (about a minute)
"""
import datetime as dt
import itertools
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "sports", "pro"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import ratings as R  # noqa: E402
from teams import HISTORY_ALIAS  # noqa: E402
from blend import choose_weight, log_loss  # noqa: E402
from common import implied, payout  # noqa: E402

TUNE = {"nba": ["2008-09", "2009-10", "2010-11"], "nhl": ["2008-09", "2009-10", "2010-11"]}
GRID = {"nba": {"half_life": [60, 120, 240, 480], "lam": [6, 12, 24, 48], "prior_keep": [0.6, 0.8, 0.9, 1.0]},
        "nhl": {"half_life": [120, 240, 480, 960], "lam": [30, 60, 120, 240], "prior_keep": [0.5, 0.7, 0.85, 1.0]}}
FIXED = {"nba": {"hca0": 2.5, "lam_hca": 50.0}, "nhl": {"hca0": 0.2, "lam_hca": 500.0}}
EARLY_MONTHS = {10, 11, 12}


def load(sport):
    d = json.load(open(os.path.join(ROOT, "data", "history", f"{sport}.json")))
    c, teams, seasons = d["cols"], d["teams"], d["seasons"]
    t0 = dt.date.fromisoformat(d["t0"])
    alias = HISTORY_ALIAS[sport]
    out = []
    for k in range(d["n"]):
        h, a = teams[c["h"][k]], teams[c["a"][k]]
        out.append({"season": seasons[c["se"][k]], "date": t0 + dt.timedelta(days=c["day"][k]),
                    "home": alias.get(h, h), "away": alias.get(a, a), "margin": c["hs"][k] - c["as"][k],
                    "neutral": bool(c["neu"][k]), "spread": c["spr"][k], "mlh": c["mlh"][k], "mla": c["mla"][k]})
    out.sort(key=lambda g: g["date"])
    return out


def walk(games, params):
    """Walk-forward predicted home margin for every game (None in a team's first season with no data)."""
    seasons = sorted({g["season"] for g in games})
    prior = None
    preds = {}
    for s in seasons:
        sg = [g for g in games if g["season"] == s]
        rows = [(g["date"], g["home"], g["away"], g["margin"], g["neutral"]) for g in sg]
        by_day = {}
        for i, g in enumerate(sg):
            by_day.setdefault(g["date"], []).append(i)
        for day, ix in sorted(by_day.items()):
            m = R.fit(rows, day, prior, **params)
            for i in ix:
                g = sg[i]
                preds[id(g)] = R.margin(m, g["home"], g["away"], g["neutral"]) if (prior or m["n"]) else None
        end = R.fit(rows, sg[-1]["date"] + dt.timedelta(days=1), prior, **params)
        prior = end["r"]
    return preds


def fit_sigma(pairs, kind):
    """kind 'nba': sd of (margin - pred). kind 'nhl': maximum-likelihood sigma for P(home win) = Phi(pred/sigma)."""
    if kind == "nba":
        return math.sqrt(sum((m - p) ** 2 for p, m in pairs) / len(pairs))
    best = None
    for s10 in range(10, 60):
        s = s10 / 10
        ll = log_loss([m > 0 for p, m in pairs], [R.p_home_win(p, s) for p, m in pairs])
        if best is None or ll < best[0]:
            best = (ll, s)
    return best[1]


def tune(sport, games):
    tune_set = set(TUNE[sport])
    best = None
    for hl, lam, pk in itertools.product(*GRID[sport].values()):
        p = {"half_life": hl, "lam": lam, "prior_keep": pk, **FIXED[sport]}
        pr = walk([g for g in games if g["season"] <= max(tune_set)], p)
        pairs = [(pr[id(g)], g["margin"]) for g in games if g["season"] in tune_set and pr.get(id(g)) is not None]
        if sport == "nba":
            score = sum((m - q) ** 2 for q, m in pairs) / len(pairs)
        else:
            sig = fit_sigma(pairs, "nhl")
            score = log_loss([m > 0 for q, m in pairs], [R.p_home_win(q, sig) for q, m in pairs])
        if best is None or score < best[0]:
            best = (score, p)
    return best[1], round(best[0], 4)


def record(bets):
    w = sum(1 for b in bets if b["won"] is True)
    l = sum(1 for b in bets if b["won"] is False)
    u = sum(b["units"] for b in bets)
    return {"bets": w + l, "w": w, "l": l, "pct": round(w / (w + l), 3) if w + l else None,
            "units": round(u, 1), "roi": round(u / (w + l), 3) if w + l else None}


def nba_eval(games, pr, seasons_test):
    res = {"seasons": {}, "bets": {}}
    rows = [g for g in games if pr.get(id(g)) is not None and g["spread"] is not None]
    for g in rows:
        g["pred"] = pr[id(g)]
        g["fair"] = -g["pred"]
        g["early"] = g["date"].month in EARLY_MONTHS
    pooled = []
    for s in seasons_test:
        train = [g for g in rows if g["season"] < s and g["season"] not in TUNE["nba"][:1]]
        test = [g for g in rows if g["season"] == s]
        if not train or not test:
            continue
        sig = fit_sigma([(g["pred"], g["margin"]) for g in train], "nba")
        wts = {}
        for e in (True, False):
            tr = [g for g in train if g["early"] == e]
            wts[e] = choose_weight([g["fair"] for g in tr], [g["spread"] for g in tr], [g["margin"] for g in tr])[0]
        for g in test:
            g["w"], g["sigma"] = wts[g["early"]], sig
            g["raw_edge"] = g["spread"] - g["fair"]
            g["blend_edge"] = g["w"] * g["raw_edge"]
        np_ = [g for g in test if g["margin"] + g["spread"] != 0]
        y = [g["margin"] + g["spread"] > 0 for g in np_]
        res["seasons"][s] = {
            "games": len(test), "weightEarly": round(wts[True], 3), "weightLate": round(wts[False], 3), "sigma": round(sig, 2),
            "mse": {"market": round(sum((g["margin"] + g["spread"]) ** 2 for g in test) / len(test), 1),
                    "model": round(sum((g["margin"] - g["pred"]) ** 2 for g in test) / len(test), 1),
                    "blend": round(sum((g["margin"] + g["spread"] - g["blend_edge"]) ** 2 for g in test) / len(test), 1)},
            "logLoss": {"market": round(log_loss(y, [0.5] * len(y)), 4),
                        "model": round(log_loss(y, [R.phi(g["raw_edge"] / g["sigma"]) for g in np_]), 4),
                        "blend": round(log_loss(y, [R.phi(g["blend_edge"] / g["sigma"]) for g in np_]), 4)}}
        pooled += test
    np_ = [g for g in pooled if g["margin"] + g["spread"] != 0]
    y = [g["margin"] + g["spread"] > 0 for g in np_]

    def bet(g, edge):
        won = (g["margin"] + g["spread"] > 0) if edge > 0 else (g["margin"] + g["spread"] < 0)
        push = g["margin"] + g["spread"] == 0
        return {"won": None if push else won, "units": 0 if push else (100 / 110 if won else -1)}
    res["pooled"] = {
        "games": len(pooled), "testSeasons": sorted({g["season"] for g in pooled}),
        "logLoss": {"market": round(log_loss(y, [0.5] * len(y)), 4),
                    "model": round(log_loss(y, [R.phi(g["raw_edge"] / g["sigma"]) for g in np_]), 4),
                    "blend": round(log_loss(y, [R.phi(g["blend_edge"] / g["sigma"]) for g in np_]), 4)},
        "rawModelBets": {str(t): record([bet(g, g["raw_edge"]) for g in pooled if abs(g["raw_edge"]) >= t]) for t in (3, 5, 7)},
        "blendBets": {str(p): record([bet(g, g["blend_edge"]) for g in pooled
                                      if R.phi(abs(g["blend_edge"]) / g["sigma"]) >= p]) for p in (0.53, 0.534, 0.54, 0.55)},
        "calibration": calib([(R.phi(abs(g["raw_edge"]) / g["sigma"]), R.phi(abs(g["blend_edge"]) / g["sigma"]),
                               (g["margin"] + g["spread"] > 0) == (g["raw_edge"] > 0)) for g in np_]),
    }
    return res, rows


def no_vig_home(g):
    a, b = implied(g["mlh"]), implied(g["mla"])
    return a / (a + b)


def best_w(rows, key="p"):
    best = None
    for k in range(0, 101):
        w = k / 100
        ll = log_loss([g["margin"] > 0 for g in rows], [R.blend_prob(g[key], g["q"], w) for g in rows])
        if best is None or ll < best[0]:
            best = (ll, w)
    return best[1]


def ml_bet(g, p_home, thr):
    """Bet the side whose probability beats its price's break-even by thr or more (at most one side)."""
    eh = p_home - implied(g["mlh"])
    ea = (1 - p_home) - implied(g["mla"])
    if max(eh, ea) < thr:
        return None
    home = eh >= ea
    odds = g["mlh"] if home else g["mla"]
    won = (g["margin"] > 0) == home
    return {"won": won, "units": payout(odds) if won else -1.0}


def nhl_eval(games, pr, seasons_test):
    res = {"seasons": {}}
    rows = [g for g in games if pr.get(id(g)) is not None and g["mlh"] is not None and g["mla"] is not None and g["margin"] != 0]
    for g in rows:
        g["pred"] = pr[id(g)]
        g["q"] = no_vig_home(g)
        g["early"] = g["date"].month in EARLY_MONTHS
    pooled = []
    for s in seasons_test:
        train = [g for g in rows if g["season"] < s]
        test = [g for g in rows if g["season"] == s]
        if not train or not test:
            continue
        sig = fit_sigma([(g["pred"], g["margin"]) for g in train], "nhl")
        for g in train + test:
            g["p"] = R.p_home_win(g["pred"], sig)
        wts = {e: best_w([g for g in train if g["early"] == e]) for e in (True, False)}
        for g in test:
            g["w"], g["sigma"] = wts[g["early"]], sig
            g["pb"] = R.blend_prob(g["p"], g["q"], g["w"])
        y = [g["margin"] > 0 for g in test]
        res["seasons"][s] = {"games": len(test), "weightEarly": wts[True], "weightLate": wts[False], "sigma": sig,
                             "logLoss": {"market": round(log_loss(y, [g["q"] for g in test]), 4),
                                         "model": round(log_loss(y, [g["p"] for g in test]), 4),
                                         "blend": round(log_loss(y, [g["pb"] for g in test]), 4)}}
        pooled += [dict(g) for g in test]
    y = [g["margin"] > 0 for g in pooled]
    res["pooled"] = {
        "games": len(pooled), "testSeasons": sorted({g["season"] for g in pooled}),
        "logLoss": {"market": round(log_loss(y, [g["q"] for g in pooled]), 4),
                    "model": round(log_loss(y, [g["p"] for g in pooled]), 4),
                    "blend": round(log_loss(y, [g["pb"] for g in pooled]), 4)},
        "rawModelBets": {str(t): record([b for b in (ml_bet(g, g["p"], t) for g in pooled) if b]) for t in (0.03, 0.05, 0.08)},
        "blendBets": {str(t): record([b for b in (ml_bet(g, g["pb"], t) for g in pooled) if b]) for t in (0.0, 0.01, 0.02, 0.03)},
        "calibration": calib([(max(g["p"], 1 - g["p"]), g["pb"] if g["p"] >= 0.5 else 1 - g["pb"], (g["margin"] > 0) == (g["p"] >= 0.5))
                              for g in pooled], bins=((0.5, 0.55), (0.55, 0.6), (0.6, 0.65), (0.65, 0.7), (0.7, 1.01))),
        "marketCalibration": calib([(max(g["q"], 1 - g["q"]), max(g["q"], 1 - g["q"]), (g["margin"] > 0) == (g["q"] >= 0.5))
                                    for g in pooled], bins=((0.5, 0.55), (0.55, 0.6), (0.6, 0.65), (0.65, 0.7), (0.7, 1.01))),
    }
    return res, rows


def calib(items, bins=((0.5, 0.53), (0.53, 0.56), (0.56, 0.6), (0.6, 0.7), (0.7, 1.01))):
    """items: (model's probability for its side, blend's probability for that side, did that side win)."""
    out = []
    for lo, hi in bins:
        b = [x for x in items if lo <= x[0] < hi]
        if len(b) >= 30:
            out.append({"modelSays": f"{lo:.0%}-{min(hi, 1):.0%}", "games": len(b), "model": round(sum(x[0] for x in b) / len(b), 3),
                        "blend": round(sum(x[1] for x in b) / len(b), 3), "won": round(sum(x[2] for x in b) / len(b), 3)})
    return out


def main():
    out, live = {"method": __doc__.split("Usage:")[0].strip()}, {}
    for sport in ("nba", "nhl"):
        games = load(sport)
        params, tune_score = tune(sport, games)
        print(sport, "settings", params, "tune score", tune_score, flush=True)
        pr = walk(games, params)
        seasons = sorted({g["season"] for g in games})
        test = [s for s in seasons if s > max(TUNE[sport])]
        if sport == "nba":
            res, rows = nba_eval(games, pr, test)
            sig = fit_sigma([(g["pred"], g["margin"]) for g in rows], "nba")
            we = choose_weight(*zip(*[(g["fair"], g["spread"], g["margin"]) for g in rows if g["early"]]))[0]
            wl = choose_weight(*zip(*[(g["fair"], g["spread"], g["margin"]) for g in rows if not g["early"]]))[0]
        else:
            res, rows = nhl_eval(games, pr, test)
            sig = fit_sigma([(g["pred"], g["margin"]) for g in rows], "nhl")
            for g in rows:
                g["p"] = R.p_home_win(g["pred"], sig)
            we, wl = best_w([g for g in rows if g["early"]]), best_w([g for g in rows if not g["early"]])
        res["settings"], res["tuneSeasons"], res["tuneScore"] = params, TUNE[sport], tune_score
        out[sport] = res
        live[sport] = {"model": f"{sport}-ratings-v1", "challenger": f"{sport}-blend-v1", "params": params,
                       "sigma": round(sig, 3), "weightEarly": round(we, 3), "weightLate": round(wl, 3),
                       "earlyMonths": sorted(EARLY_MONTHS), "fitSeasons": f"{seasons[0]} to {seasons[-1]}", "games": len(rows)}
        print(sport, json.dumps(res["pooled"]["logLoss"]), "live", live[sport], flush=True)
    json.dump(out, open(os.path.join(HERE, "pro_v1_results.json"), "w"), indent=1, default=str)
    live["fittedOn"] = str(dt.date.today())
    live["betRules"] = {
        "nba-ratings-v1": "spread, |posted - fair| >= 3 points", "nba-blend-v1": "spread, blended cover probability >= 53.4%",
        "nhl-ratings-v1": "moneyline, model probability beats the price's break-even by 3+ points",
        "nhl-blend-v1": "moneyline, blended probability beats the price's break-even by 1+ point"}
    json.dump(live, open(os.path.join(ROOT, "sports", "pro", "params.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
