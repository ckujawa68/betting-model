"""H20: k-means clusters of college basketball games (pre-registered 2026-12-10).
Run from anywhere: python3 experiments/cluster_v1.py > experiments/cluster_v1_results.json
Also writes experiments/cluster_v1_frozen.json (the k=10 model frozen for the H21 forward test)."""
import sys, os, json
import numpy as np, pandas as pd
from scipy.stats import binomtest
from sklearn.cluster import KMeans
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, R + "/engine"); os.chdir(R)
import hypolab as H

g = H.load_history("cbb")
g = g[g.spr.notna() & g.tot.notna() & g.hs.notna() & g["as"].notna()].copy()
g = g.sort_values("date", kind="stable").reset_index(drop=True)

# season-to-date features from games BEFORE each game
state = {}
rows = []
for i, r in enumerate(g.itertuples(index=False)):
    se = r.season
    hk, ak = (se, r.home), (se, r.away)
    hsx = state.get(hk, {"n": 0, "m": 0.0, "c": 0.0, "last": None})
    asx = state.get(ak, {"n": 0, "m": 0.0, "c": 0.0, "last": None})
    def rest(s): return (r.date - s["last"]).days if s["last"] is not None else np.nan
    rows.append((hsx["n"], hsx["m"] / max(hsx["n"], 1), hsx["c"] / max(hsx["n"], 1), rest(hsx),
                 asx["n"], asx["m"] / max(asx["n"], 1), asx["c"] / max(asx["n"], 1), rest(asx)))
    margin = r.hs - r._5  # home margin
    hcov = margin + r.spr          # home cover margin
    for k, s, mg, cv in ((hk, hsx, margin, hcov), (ak, asx, -margin, -hcov)):
        state[k] = {"n": s["n"] + 1, "m": s["m"] + mg, "c": s["c"] + cv, "last": r.date}
F = pd.DataFrame(rows, columns=["h_n", "h_m", "h_c", "h_rest", "a_n", "a_m", "a_c", "a_rest"])
g = pd.concat([g, F], axis=1)
g = g[(g.h_n >= 5) & (g.a_n >= 5)].copy()
start = pd.to_datetime(g.season.str[:4] + "-11-01")
g["day"] = (g.date - start).dt.days
g["h_rest"] = g.h_rest.clip(upper=10).fillna(10); g["a_rest"] = g.a_rest.clip(upper=10).fillna(10)
g["gap"] = (g.h_m - g.a_m) + g.spr            # line vs simple form (positive: line kinder to home than form says)
g["neu"] = g.neu.astype(float)
feats = ["spr", "tot", "neu", "day", "h_n", "h_m", "h_c", "h_rest", "a_n", "a_m", "a_c", "a_rest", "gap"]
hm = g.hs - g["as"] + g.spr
g["home_cov"] = np.where(hm > 0, 1, np.where(hm < 0, 0, np.nan))
tt = g.hs + g["as"] - g.tot
g["over"] = np.where(tt > 0, 1, np.where(tt < 0, 0, np.nan))

disc = g.season <= "2022-23"; test = g.season.isin(["2023-24", "2024-25"]); vault = g.season == "2025-26"
mu, sd = g.loc[disc, feats].mean(), g.loc[disc, feats].std()
X = ((g[feats] - mu) / sd).values

def run(k, out):
    km = KMeans(n_clusters=k, n_init=10, random_state=0).fit(X[disc.values])
    g["cl"] = km.predict(X)
    res = {"k": k, "markets": {}}
    for mkt, col in (("spread", "home_cov"), ("total", "over")):
        sel = []; prof = []
        for c in range(k):
            y = g.loc[disc & (g.cl == c), col].dropna()
            n, w = len(y), int(y.sum()); p = binomtest(w, n, 0.5).pvalue if n else 1
            prof.append({"cluster": c, "n": n, "rate": round(w / n, 4) if n else None, "p": round(p, 4)})
            if p < 0.05: sel.append((c, 1 if w / n > 0.5 else 0))
        def score(mask):
            hits = n = 0
            for c, side in sel:
                y = g.loc[mask & (g.cl == c), col].dropna()
                hits += int((y == side).sum()); n += len(y)
            return {"n": n, "wins": hits, "rate": round(hits / n, 4) if n else None,
                    "roi_at_-110": round((hits * 100 / 110 - (n - hits)) / n, 4) if n else None}
        t1, t2 = score(g.season == "2023-24"), score(g.season == "2024-25"); tc = score(test)
        passed = bool(tc["n"] >= 300 and tc["rate"] and tc["rate"] >= 0.524 and t1["rate"] and t1["rate"] >= 0.524 and t2["rate"] and t2["rate"] >= 0.524)
        res["markets"][mkt] = {"selected": [{"cluster": c, "side": ("home" if side else "away") if mkt == "spread" else ("over" if side else "under")} for c, side in sel],
                               "discovery_profile": prof, "test_2023_24": t1, "test_2024_25": t2, "test_combined": tc, "pass": passed,
                               "vault_2025_26": score(vault) if passed else "not opened"}
    # describe clusters (feature means, original units)
    res["centers"] = pd.DataFrame(km.cluster_centers_ * sd.values + mu.values, columns=feats).round(2).to_dict("records")
    out.append(res)
    if k == 10:
        json.dump({"frozenOn": "2026-12-10", "hypothesis": "H21", "k": 10, "features": feats,
                   "mean": mu.round(6).tolist(), "std": sd.round(6).tolist(),
                   "centers_std": np.round(km.cluster_centers_, 6).tolist(),
                   "overClusters": [s["cluster"] for s in res["markets"]["total"]["selected"] if s["side"] == "over"]}, open("experiments/cluster_v1_frozen.json", "w"), indent=1)

out = []
for k in (10, 6, 15):
    run(k, out)
print(json.dumps({"games": int(len(g)), "discovery": int(disc.sum()), "test": int(test.sum()), "vault": int(vault.sum()),
                  "results": out}, indent=1))
