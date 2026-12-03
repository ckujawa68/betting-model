"""Market-blended college basketball model, walk-forward test (blend v1).

Question: the ratings model's 8-12 point edges against the posted line look overconfident. If the fair
line is a weighted blend of the model and the market,
    blended fair home spread = w * model fair spread + (1 - w) * posted home spread,
what weight w should the model get, and does the blend beat the market on unseen seasons?

Method (no peeking):
 1. Model predictions are walk-forward: every game is predicted from a fit on games before its date only,
    with the same settings and prior as the live model (sports/cbb/run_live.py).
 2. For each test season, w (and the spread of results around the fair line, sigma) is chosen on the
    earlier seasons only, by squared error of the home margin. Then the test season is scored once.
 3. Scores: mean squared error of the margin, log loss of "home covers" probability against the
    market (0.5 at the posted line), and the record of bets at several blended-edge thresholds.

Lines: data/history/cbb.json (Covers closing spreads, -110 assumed). Live picks use morning lines,
which should be softer than these closes, so the weight found here is a conservative floor.

Usage: python -I experiments/blend_v1.py <hoopR mbb dir> [out.json]
  hoopR files needed: team_box_<S>.parquet and mbb_schedule_<S>.parquet for S = 2016..2024.
Writes experiments/blend_v1_results.json (and the prediction table as blend_v1_preds.csv.gz next to it).
"""
import datetime as dt
import json
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "sports", "cbb"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import cbbmodel as M  # noqa: E402
from blend import choose_weight, cover_prob as _cp, log_loss, grid_mse  # noqa: E402


def cover_prob(e, s):
    return np.array(_cp(list(e), list(s)))

M.HALF_LIFE = 60.0
M.LAM = 0.5
M.LAM_T = 0.5
SEASONS = list(range(2017, 2025))       # ESPN season numbers (2017 = 2016-17); 2016 has no prior season here
MIN_TRAIN_SEASONS = 2
THRESHOLDS = [0.5, 1.0, 1.5, 2.0, 3.0]


def walk_forward_preds(base, season):
    P = M.load_season(base, season - 1)
    G = M.load_season(base, season)
    prior = M.season_end_prior(P, P["date"].max() + dt.timedelta(days=1))
    cnt = pd.concat([P["home"], P["away"]]).value_counts()
    d1 = {t for t in cnt.index if cnt[t] >= 15}
    G = G[G["home"].isin(d1) & G["away"].isin(d1)].reset_index(drop=True)
    out = []
    for day, games in G.groupby("date"):
        m = M.fit(G, day, prior)
        n_before = int((G["date"] < day).sum())
        for g in games.itertuples(index=False):
            p = M.predict(m, g.home, g.away, bool(g.neutral))
            if p is None:
                continue
            out.append(dict(season=season, date=str(day), home=g.home_name, away=g.away_name, neutral=int(g.neutral),
                            fair=round(-p[0], 2), margin=g.hp - g.ap, gamesBefore=n_before))
    return pd.DataFrame(out)


def load_lines():
    d = json.load(open(os.path.join(ROOT, "data", "history", "cbb.json")))
    c, teams = d["cols"], d["teams"]
    t0 = dt.date.fromisoformat(d["t0"])
    df = pd.DataFrame({"date": [str(t0 + dt.timedelta(days=x)) for x in c["day"]],
                       "home": [teams[i] for i in c["h"]], "away": [teams[i] for i in c["a"]],
                       "line": c["spr"], "hs": c["hs"], "as": c["as"]})
    return df[df["line"].notna()]


def record(sub):
    covers = sub["side_margin"] + sub["side_line"]
    w, l = int((covers > 0).sum()), int((covers < 0).sum())
    return {"bets": w + l, "w": w, "l": l, "pct": round(w / (w + l), 3) if w + l else None,
            "roi": round((w * 100 / 110 - l) / (w + l), 3) if w + l else None}


def bets(df, edge_col, thr):
    s = df[df[edge_col].abs() >= thr].copy()
    home = s[edge_col] > 0
    s["side_margin"] = np.where(home, s["margin"], -s["margin"])
    s["side_line"] = np.where(home, s["line"], -s["line"])
    return record(s)


def main(base, outp):
    preds = []
    for S in SEASONS:
        p = walk_forward_preds(base, S)
        print(f"season {S}: {len(p)} walk-forward predictions", flush=True)
        preds.append(p)
    P = pd.concat(preds, ignore_index=True)
    L = load_lines()
    J = P.merge(L, on=["date", "home", "away"], how="inner")
    J = J[(J["margin"] == J["hs"] - J["as"])]          # same game, same score
    J = J[J["gamesBefore"] > 0].reset_index(drop=True)
    J["month"] = pd.to_datetime(J["date"]).dt.month
    J["early"] = J["month"].isin([11, 12])
    J["cover"] = np.sign(J["margin"] + J["line"])       # +1 home covers, -1 away, 0 push
    print(f"joined {len(J)} games with closing lines")
    J.to_csv(os.path.join(HERE, "blend_v1_preds.csv.gz"), index=False, compression="gzip")

    res = {"method": __doc__.split("Usage:")[0].strip(), "seasons": {}, "pooled": {}}
    pooled = []
    for S in SEASONS:
        train = J[J["season"] < S]
        test = J[J["season"] == S].copy()
        if train["season"].nunique() < MIN_TRAIN_SEASONS or test.empty:
            continue
        w, sigma = choose_weight(train["fair"].values, train["line"].values, train["margin"].values)
        we, se_ = choose_weight(*(train[train["early"]][k].values for k in ("fair", "line", "margin")))
        wl, sl = choose_weight(*(train[~train["early"]][k].values for k in ("fair", "line", "margin")))
        test["w"] = np.where(test["early"], we, wl)
        test["sigma"] = np.where(test["early"], se_, sl)
        test["rawEdge"] = test["line"] - test["fair"]
        test["blendEdge"] = test["w"] * test["rawEdge"]
        np_ = test[test["cover"] != 0]
        y = (np_["cover"] > 0).astype(float).values
        s = {"trainSeasons": sorted(int(x) for x in train["season"].unique()), "games": int(len(test)),
             "weight": round(w, 3), "weightEarly": round(we, 3), "weightLate": round(wl, 3), "sigma": round(sigma, 2),
             "mse": {"market": round(float(np.mean((test["margin"] + test["line"]) ** 2)), 1),
                     "model": round(float(np.mean((test["margin"] + test["fair"]) ** 2)), 1),
                     "blend": round(float(np.mean((test["margin"] + test["line"] - test["blendEdge"]) ** 2)), 1)},
             "logLoss": {"market": round(log_loss(y, np.full(len(y), 0.5)), 4),
                         "modelRaw": round(log_loss(y, cover_prob(np_["rawEdge"].values, np_["sigma"].values)), 4),
                         "blend": round(log_loss(y, cover_prob(np_["blendEdge"].values, np_["sigma"].values)), 4)},
             "rawModelBets": {f"{t}": bets(test, "rawEdge", t) for t in (3, 5, 7)},
             "blendBets": {f"{t}": bets(test, "blendEdge", t) for t in THRESHOLDS}}
        res["seasons"][str(S)] = s
        pooled.append(test)
        print(S, json.dumps({k: s[k] for k in ("weight", "weightEarly", "weightLate", "sigma", "mse", "logLoss")}))
    T = pd.concat(pooled, ignore_index=True)
    Tn = T[T["cover"] != 0]
    y = (Tn["cover"] > 0).astype(float).values
    # calibration of the raw model: what its edges claim vs how often they covered
    cal = []
    for lo, hi in ((0, 1.5), (1.5, 3), (3, 5), (5, 7), (7, 10), (10, 99)):
        sub = Tn[(Tn["rawEdge"].abs() >= lo) & (Tn["rawEdge"].abs() < hi)]
        if len(sub) < 30:
            continue
        side_cov = np.where(sub["rawEdge"] > 0, sub["cover"] > 0, sub["cover"] < 0)
        claim = cover_prob(sub["rawEdge"].abs().values, sub["sigma"].values)
        cal.append({"edge": f"{lo}-{hi}" if hi < 99 else f"{lo}+", "games": int(len(sub)),
                    "modelSays": round(float(claim.mean()), 3), "covered": round(float(side_cov.mean()), 3),
                    "blendSays": round(float(cover_prob((sub["w"] * sub["rawEdge"].abs()).values, sub["sigma"].values).mean()), 3)})
    res["pooled"] = {
        "testSeasons": sorted(int(x) for x in T["season"].unique()), "games": int(len(T)),
        "logLoss": {"market": round(log_loss(y, np.full(len(y), 0.5)), 4),
                    "modelRaw": round(log_loss(y, cover_prob(Tn["rawEdge"].values, Tn["sigma"].values)), 4),
                    "blend": round(log_loss(y, cover_prob(Tn["blendEdge"].values, Tn["sigma"].values)), 4)},
        "rawModelBets": {f"{t}": bets(T, "rawEdge", t) for t in (3, 5, 7)},
        "blendBets": {f"{t}": bets(T, "blendEdge", t) for t in THRESHOLDS},
        "calibration": cal,
        "weightCurve": grid_mse(J["fair"].values, J["line"].values, J["margin"].values, step=0.05),
    }
    # weights to use live: fitted on every season we have
    wa, sa = choose_weight(J["fair"].values, J["line"].values, J["margin"].values)
    we, se_ = choose_weight(*(J[J["early"]][k].values for k in ("fair", "line", "margin")))
    wl, sl = choose_weight(*(J[~J["early"]][k].values for k in ("fair", "line", "margin")))
    res["live"] = {"weight": round(wa, 3), "sigma": round(sa, 2), "weightEarly": round(we, 3), "sigmaEarly": round(se_, 2),
                   "weightLate": round(wl, 3), "sigmaLate": round(sl, 2), "fitSeasons": SEASONS, "games": int(len(J))}
    json.dump(res, open(outp, "w"), indent=1)
    print(json.dumps(res["pooled"], indent=1)[:3000])
    print("live", res["live"])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, "blend_v1_results.json"))
