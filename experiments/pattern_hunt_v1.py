"""H22: pattern hunt in 15 dimensions (pre-registered 2026-12-10, see betmodel H22).

Hunters: A) projection pursuit (L2 logistic regression), B) gradient-boosted trees, C) Mapper (topological data analysis).
Fit on 2015-16..2022-23, judged on 2023-24 and 2024-25. The 2025-26 vault stays closed unless a hunter passes.
Usage: python3 experiments/pattern_hunt_v1.py  -> experiments/pattern_hunt_v1_results.json (+ _viz.json for the page)
"""
import sys, os, json, math
import numpy as np, pandas as pd
from scipy.stats import binomtest
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.decomposition import PCA
from sklearn.cluster import KMeans

R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, R + "/engine"); os.chdir(R)
import hypolab as H

g = H.load_history("cbb")
g = g[g.spr.notna() & g.tot.notna() & g.hs.notna() & g["as"].notna()].sort_values("date", kind="stable").reset_index(drop=True)
state, rows = {}, []
for r in g.itertuples(index=False):
    hk, ak = (r.season, r.home), (r.season, r.away)
    z = {"n": 0, "m": 0.0, "c": 0.0, "o": 0.0, "last": None}
    hs_, as_ = state.get(hk, z), state.get(ak, z)
    rest = lambda s: (r.date - s["last"]).days if s["last"] is not None else np.nan
    av = lambda s, k: s[k] / s["n"] if s["n"] else np.nan
    rows.append((hs_["n"], av(hs_, "m"), av(hs_, "c"), rest(hs_), av(hs_, "o"), as_["n"], av(as_, "m"), av(as_, "c"), rest(as_), av(as_, "o")))
    mg = r.hs - r._5; cov = mg + r.spr; ov = r.hs + r._5 - r.tot
    for k, s, m, c in ((hk, hs_, mg, cov), (ak, as_, -mg, -cov)):
        state[k] = {"n": s["n"] + 1, "m": s["m"] + m, "c": s["c"] + c, "o": s["o"] + ov, "last": r.date}
F = pd.DataFrame(rows, columns=["h_n", "h_m", "h_c", "h_rest", "h_ov", "a_n", "a_m", "a_c", "a_rest", "a_ov"])
g = pd.concat([g, F], axis=1)
g = g[(g.h_n >= 5) & (g.a_n >= 5)].copy()
g["day"] = (g.date - pd.to_datetime(g.season.str[:4] + "-11-01")).dt.days
for c in ("h_rest", "a_rest"):
    g[c] = g[c].clip(upper=10).fillna(10)
g["gap"] = (g.h_m - g.a_m) + g.spr
g["neu"] = g.neu.astype(float)
FE = ["spr", "tot", "neu", "day", "h_n", "h_m", "h_c", "h_rest", "a_n", "a_m", "a_c", "a_rest", "gap", "h_ov", "a_ov"]
hm = g.hs - g["as"] + g.spr; tt = g.hs + g["as"] - g.tot
g["home_cov"] = np.where(hm > 0, 1, np.where(hm < 0, 0, np.nan))
g["over"] = np.where(tt > 0, 1, np.where(tt < 0, 0, np.nan))
g = g.reset_index(drop=True)
disc = (g.season <= "2022-23").values; t1 = (g.season == "2023-24").values; t2 = (g.season == "2024-25").values
test = t1 | t2
mu, sd = g.loc[disc, FE].mean(), g.loc[disc, FE].std()
X = ((g[FE] - mu) / sd).values


def grade(mask, side, y):
    """side: 1 bet home/over, 0 bet away/under. Returns wins, n (pushes dropped)."""
    yy, ss = y[mask], side[mask]; ok = ~np.isnan(yy)
    return int((yy[ok] == ss[ok]).sum()), int(ok.sum())


def summary(sel, side, y):
    out = {}
    for nm, m in (("t2023_24", t1), ("t2024_25", t2), ("combined", test)):
        w, n = grade(sel & m, side, y)
        out[nm] = {"n": n, "wins": w, "rate": round(w / n, 4) if n else None, "roi_110": round((w * 100 / 110 - (n - w)) / n, 4) if n else None}
    return out


def confident_bets(p, y_disc_mask):
    edge = np.abs(p - 0.5)
    thr = np.quantile(edge[disc], 0.90)
    return edge >= thr, (p > 0.5).astype(float), float(thr)


def fit_predict(kind, y, shuffle_seed=None):
    tr = disc & ~np.isnan(y)
    yt = y[tr].copy()
    if shuffle_seed is not None:
        np.random.default_rng(shuffle_seed).shuffle(yt)
    if kind == "A":
        m = LogisticRegression(C=0.1, max_iter=2000).fit(X[tr], yt)
    else:
        m = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=300, min_samples_leaf=200, random_state=0).fit(X[tr], yt)
    return m, m.predict_proba(X)[:, 1]


results, viz = {}, {"features": FE}
for mkt, col in (("spread", "home_cov"), ("total", "over")):
    y = g[col].values.astype(float)
    results[mkt] = {}
    for kind in ("A", "B"):
        m, p = fit_predict(kind, y)
        sel, side, thr = confident_bets(p, disc)
        res = summary(sel, side, y)
        w_d, n_d = grade(sel & disc, side, y)
        res["discovery"] = {"n": n_d, "rate": round(w_d / n_d, 4)}
        null = []
        for s in range(20):
            _, pn = fit_predict(kind, y, shuffle_seed=100 + s)
            seln, siden, _ = confident_bets(pn, disc)
            w, n = grade(seln & test, siden, y)
            null.append(round(w / n, 4) if n else 0.5)
        res["null_test_rates"] = null
        res["null_p95"] = float(np.quantile(null, 0.95))
        c = res["combined"]
        res["pass"] = bool(c["n"] >= 300 and res["t2023_24"]["rate"] >= 0.524 and res["t2024_25"]["rate"] >= 0.524 and c["rate"] > res["null_p95"])
        if kind == "A":
            res["weights"] = dict(zip(FE, np.round(m.coef_[0], 4).tolist()))
            viz[f"{mkt}_A_weights"] = res["weights"]
            # the 1-D projection pursuit view: binned score vs outcome, discovery and test
            sc = X @ m.coef_[0]
            q = np.quantile(sc[disc], np.linspace(0, 1, 11))
            bins = np.clip(np.searchsorted(q, sc, side="right") - 1, 0, 9)
            viz[f"{mkt}_A_deciles"] = [{"bin": b, "disc": list(grade((bins == b) & disc, np.ones(len(y)), y)), "test": list(grade((bins == b) & test, np.ones(len(y)), y))} for b in range(10)]
        else:
            # where B's confident bets sit, for the page: fraction by decile of A's score is enough; store importance via drop-column on test? keep simple
            viz[f"{mkt}_B_null"] = null
        viz[f"{mkt}_{kind}_summary"] = {k: res[k] for k in ("discovery", "t2023_24", "t2024_25", "combined", "null_p95", "pass")}
        results[mkt][kind] = res

# C) Mapper
pca = PCA(2).fit(X[disc]); L = pca.transform(X)
lo = np.quantile(L[disc], 0.02, axis=0); hi = np.quantile(L[disc], 0.98, axis=0)
nb, ov = 8, 0.4
width = (hi - lo) / (nb - (nb - 1) * ov); step = width * (1 - ov)
nodes, members = [], []
rng_seed = 0
for i in range(nb):
    for j in range(nb):
        a0 = (lo + np.array([i, j]) * step).astype(float); a1 = a0 + width
        if i == 0: a0[0] = -np.inf
        if j == 0: a0[1] = -np.inf
        if i == nb - 1: a1[0] = np.inf
        if j == nb - 1: a1[1] = np.inf
        inside = np.all((L >= a0) & (L <= a1), axis=1)
        d_idx = np.where(inside & disc)[0]
        if len(d_idx) < 30:
            continue
        k = max(1, math.ceil(len(d_idx) / 500))
        km = KMeans(n_clusters=k, n_init=5, random_state=0).fit(X[d_idx])
        all_idx = np.where(inside)[0]
        lab_all = km.predict(X[all_idx])
        for c in range(k):
            mem = all_idx[lab_all == c]
            nodes.append({"cell": [i, j], "k": c}); members.append(mem)
# node stats and edges
mapper = {}
for mkt, col in (("spread", "home_cov"), ("total", "over")):
    y = g[col].values.astype(float)
    sel_games = np.zeros(len(g), bool); side = np.full(len(g), np.nan)
    stats = []
    for nd, mem in zip(nodes, members):
        md = mem[disc[mem]]; yd = y[md]; yd = yd[~np.isnan(yd)]
        mt = mem[test[mem]]; yt_ = y[mt]; yt_ = yt_[~np.isnan(yt_)]
        n, w = len(yd), int(yd.sum()); p = binomtest(w, n, 0.5).pvalue if n else 1.0
        pick = bool(n >= 150 and p < 0.01)
        if pick:
            s = 1.0 if w / n > 0.5 else 0.0
            new = mt[~sel_games[mt]]
            sel_games[new] = True; side[new] = s
        stats.append({"n_disc": n, "rate_disc": round(w / n, 4) if n else None, "p": round(p, 5),
                      "n_test": int(len(yt_)), "rate_test": round(float(yt_.mean()), 4) if len(yt_) else None, "selected": pick})
    res = summary(sel_games, side, y)
    res["nodes_selected"] = int(sum(s["selected"] for s in stats))
    c = res["combined"]
    res["pass"] = bool(c["n"] >= 300 and (res["t2023_24"]["rate"] or 0) >= 0.524 and (res["t2024_25"]["rate"] or 0) >= 0.524)
    results[mkt]["C"] = res
    mapper[mkt] = stats
pos = [L[mem[disc[mem]]].mean(0).round(3).tolist() for mem in members]
sets = [set(mem[disc[mem]].tolist()) for mem in members]
edges = []
for a in range(len(nodes)):
    for b in range(a + 1, len(nodes)):
        if abs(nodes[a]["cell"][0] - nodes[b]["cell"][0]) <= 1 and abs(nodes[a]["cell"][1] - nodes[b]["cell"][1]) <= 1:
            sh = len(sets[a] & sets[b])
            if sh >= 20:
                edges.append([a, b, sh])
viz["mapper"] = {"pos": pos, "size": [len(s) for s in sets], "edges": edges, "spread": mapper["spread"], "total": mapper["total"],
                 "pcaLoad": np.round(pca.components_, 3).tolist(), "pcaVar": np.round(pca.explained_variance_ratio_, 3).tolist()}
for mkt in ("spread", "total"):
    viz[f"{mkt}_C_summary"] = {k: results[mkt]["C"][k] for k in ("t2023_24", "t2024_25", "combined", "nodes_selected", "pass")}
base = {mkt: {s: round(float(np.nanmean(g.loc[m, col])), 4) for s, m in (("disc", disc), ("t2023_24", t1), ("t2024_25", t2))} for mkt, col in (("spread", "home_cov"), ("total", "over"))}
out = {"games": int(len(g)), "discovery": int(disc.sum()), "test": int(test.sum()), "baseRates": base, "results": results}
viz["baseRates"] = base; viz["games"] = out["games"]
json.dump(out, open("experiments/pattern_hunt_v1_results.json", "w"), indent=1)
json.dump(viz, open("experiments/pattern_hunt_v1_viz.json", "w"))
for mkt in ("spread", "total"):
    for kind in ("A", "B", "C"):
        r = results[mkt][kind]
        print(mkt, kind, "disc", r.get("discovery"), "| 23-24", r["t2023_24"], "| 24-25", r["t2024_25"], "| comb", r["combined"], "| null95", r.get("null_p95"), "| PASS" if r["pass"] else "| fail")
print("base", base, "nodes", len(nodes), "edges", len(edges))

if __name__ == "__main__" and os.environ.get("H22_EXPLORE"):
    # Exploration only (after the pre-registered verdict): top decile of the spread projection, by season
    y = g["home_cov"].values.astype(float)
    m = LogisticRegression(C=0.1, max_iter=2000).fit(X[disc & ~np.isnan(y)], y[disc & ~np.isnan(y)])
    sc = X @ m.coef_[0]; q9 = np.quantile(sc[disc], 0.9)
    for s in sorted(g.season.unique()):
        if s == "2025-26":
            continue
        mk = (g.season == s).values & (sc >= q9) & ~np.isnan(y)
        print("EXPLORE top-decile home side", s, int(mk.sum()), round(float(y[mk].mean()), 4))

if __name__ == "__main__" and os.environ.get("H23_FREEZE"):
    y = g["home_cov"].values.astype(float)
    m = LogisticRegression(C=0.1, max_iter=2000).fit(X[disc & ~np.isnan(y)], y[disc & ~np.isnan(y)])
    sc = X @ m.coef_[0] + m.intercept_[0]
    thr = float(np.quantile(sc[disc], 0.9))
    json.dump({"hypothesis": "H23", "frozenOn": "2026-12-10", "features": FE, "mean": mu.round(6).tolist(), "std": sd.round(6).tolist(),
               "weights": np.round(m.coef_[0], 6).tolist(), "intercept": round(float(m.intercept_[0]), 6), "threshold": round(thr, 6),
               "rule": "bet the home side when intercept + weights . ((x - mean) / std) >= threshold"},
              open("experiments/projection_h23_frozen.json", "w"), indent=1)
    print("frozen", thr)

if __name__ == "__main__" and os.environ.get("H23_VAULT"):
    fz = json.load(open("experiments/projection_h23_frozen.json"))
    assert fz["features"] == FE
    Xf = ((g[FE] - np.array(fz["mean"])) / np.array(fz["std"])).values
    sc = Xf @ np.array(fz["weights"]) + fz["intercept"]
    y = g["home_cov"].values.astype(float)
    v = (g.season == "2025-26").values & (sc >= fz["threshold"]) & ~np.isnan(y)
    w, n = int(y[v].sum()), int(v.sum())
    allv = (g.season == "2025-26").values & ~np.isnan(y)
    res = {"hypothesis": "H23", "vault": "2025-26", "bets": n, "wins": w, "rate": round(w / n, 4) if n else None,
           "roi_110": round((w * 100 / 110 - (n - w)) / n, 4) if n else None, "vaultHomeCoverRate": round(float(y[allv].mean()), 4),
           "pass": bool(n >= 150 and w / n >= 0.524)}
    json.dump(res, open("experiments/projection_h23_vault.json", "w"), indent=1)
    print("VAULT", res)
