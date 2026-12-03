"""Experiment: turn every college basketball game into a vector of pre-game numbers and learn weights.
Train 2015-16..2020-21, test 2021-22..2023-24 (seasons the model never saw).
Usage: python3 experiments/vector_v1.py data/history/cbb.json
Results: experiments/vector_v1_results.md"""
import json, sys, numpy as np, datetime as dt
from collections import defaultdict, deque
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import StandardScaler
d = json.load(open(sys.argv[1])); c = d['cols']; n = d['n']
t0 = dt.date(2006,1,1)
order = sorted(range(n), key=lambda i: c['day'][i])
# rolling state per (season, team)
mar = defaultdict(list); ats = defaultdict(lambda: deque(maxlen=10)); allats = defaultdict(list)
rows = []
for i in order:
    s, h, a = c['se'][i], c['h'][i], c['a'][i]
    spr, hs, as_ = c['spr'][i], c['hs'][i], c['as'][i]
    if spr is None or hs is None: continue
    mh, ma = mar[(s,h)], mar[(s,a)]
    if len(mh) >= 4 and len(ma) >= 4:
        neu = c['neu'][i] or 0
        rh, ra = c['rh'][i], c['ra'][i]
        rd = 0 if rh is None or ra is None else max(-4, min(4, rh - ra))
        mon = (t0 + dt.timedelta(days=c['day'][i])).month
        pred = np.mean(mh) - np.mean(ma) + (0 if neu else 3.0)
        cover = hs - as_ + spr
        if cover != 0:
            rows.append(dict(se=s, y=int(cover > 0),
              spread=spr, homedog=int(spr > 0), neutral=neu, novdec=int(mon in (11,12)),
              rest=rd, total=c['tot'][i] or 140,
              ratingGap=pred + spr,                      # our crude rating says home covers by this much
              homeForm=np.mean(ats[(s,h)]) if ats[(s,h)] else 0, awayForm=np.mean(ats[(s,a)]) if ats[(s,a)] else 0,
              homeSeasonATS=np.mean(allats[(s,h)]) if allats[(s,h)] else 0, awaySeasonATS=np.mean(allats[(s,a)]) if allats[(s,a)] else 0))
    m = hs - as_; cv = m + spr
    mar[(s,h)].append(m); mar[(s,a)].append(-m)
    ats[(s,h)].append(cv); ats[(s,a)].append(-cv); allats[(s,h)].append(cv); allats[(s,a)].append(-cv)
F = ['spread','homedog','neutral','novdec','rest','total','ratingGap','homeForm','awayForm','homeSeasonATS','awaySeasonATS']
X = np.array([[r[f] for f in F] for r in rows], float); y = np.array([r['y'] for r in rows]); se = np.array([r['se'] for r in rows])
tr, te = se <= 5, se >= 6
sc = StandardScaler().fit(X[tr]); Xs = sc.transform(X)
print(f"games with features: {len(rows)}  train {tr.sum()} (2015-16..2020-21)  test {te.sum()} (2021-22..2023-24)")
print(f"home cover rate train {y[tr].mean():.3f} test {y[te].mean():.3f}")
def report(name, p):
    pt = p[te]; yt = y[te]
    acc = ((pt > .5) == yt).mean()
    ll = -np.mean(yt*np.log(pt) + (1-yt)*np.log(1-pt))
    out = [f"{name}: test accuracy {acc:.3f}, log loss {ll:.4f} (coin flip 0.6931)"]
    for thr in (0.53, 0.55, 0.57):
        sel = (pt >= thr) | (pt <= 1-thr)
        if sel.sum():
            win = (((pt > .5) == yt)[sel]).mean()
            out.append(f"   confidence {thr:.0%}+: {sel.sum():5d} bets, {win:.3f} right")
    print("\n".join(out))
lr = LogisticRegression(C=0.5, max_iter=2000).fit(Xs[tr], y[tr])
report("Weighted vector (logistic regression)", lr.predict_proba(Xs)[:,1])
print("   learned weights (per 1 std dev):", ", ".join(f"{f} {w:+.3f}" for f, w in sorted(zip(F, lr.coef_[0]), key=lambda t: -abs(t[1]))))
gb = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_depth=3, l2_regularization=1.0).fit(X[tr], y[tr])
report("Boosted trees (finds combinations)", gb.predict_proba(X)[:,1])
# nearest neighbours: weight the vector by |logistic weight| so important features count more
w = np.abs(lr.coef_[0]); Xw = Xs * w / w.sum()
nn = NearestNeighbors(n_neighbors=300).fit(Xw[tr]); _, idx = nn.kneighbors(Xw[te])
pk = np.full(len(y), .5); pk[np.where(te)[0]] = y[tr][idx].mean(axis=1)
report("Similar games (300 nearest past games)", np.clip(pk, 1e-3, 1-1e-3))
