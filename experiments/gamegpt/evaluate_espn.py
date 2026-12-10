import json, glob, math
import numpy as np, pandas as pd
rows = []
for f in sorted(glob.glob("sims_[a-z].json")):
    rows += json.load(open(f))["games"]
p = pd.read_parquet("data/mbb/mbb/pbp/parquet/play_by_play_2026.parquet", columns=["game_id", "pregame_home_prob"])
pre = p.groupby("game_id").pregame_home_prob.first()
tok = pd.read_csv("tok/games.csv")
# simple baseline: each team's average margin in TRAINING games (2025-26 before Feb 15), home edge +3
tr = tok[(tok.season == 2026) & (tok.date < "2026-02-15")]
mg = {}
for r in tr.itertuples():
    mg.setdefault(r.home, []).append(r.home_score - r.away_score); mg.setdefault(r.away, []).append(r.away_score - r.home_score)
avg = {k: np.mean(v) for k, v in mg.items()}
out = []
for g in rows:
    pe = pre.get(g["game_id"])
    if pe is None or pd.isna(pe):
        continue
    hw = 1.0 if g["actual_margin"] > 0 else 0.0
    simp = min(max(g["sim_home_win"], 0.02), 0.98)
    base = avg.get(g["home"], 0) - avg.get(g["away"], 0) + 3
    out.append(dict(hw=hw, sim=simp, espn=float(pe), am=g["actual_margin"], sm=g["sim_margin_mean"], base=base, st=g["sim_total_mean"], atot=g["actual_total"]))
D = pd.DataFrame(out)
br = lambda p: float(np.mean((p - D.hw) ** 2)); ll = lambda p: float(-np.mean(D.hw * np.log(p) + (1 - D.hw) * np.log(1 - p)))
rm = lambda e: float(np.sqrt(np.mean(e ** 2)))
res = {"games": len(D), "home_win_rate": float(D.hw.mean()),
       "brier": {"gamegpt": br(D.sim), "espn_pregame": br(D.espn.clip(.01, .99)), "coin_flip_0.5": br(np.full(len(D), .5)), "blend": br((D.sim + D.espn) / 2)},
       "logloss": {"gamegpt": ll(D.sim), "espn_pregame": ll(D.espn.clip(.01, .99)), "blend": ll(((D.sim + D.espn) / 2).clip(.01, .99))},
       "margin_rmse": {"gamegpt": rm(D.sm - D.am), "season_avg_baseline": rm(D.base - D.am), "always_home_by_3": rm(3 - D.am)},
       "margin_corr": {"gamegpt_vs_actual": float(np.corrcoef(D.sm, D.am)[0, 1]), "baseline_vs_actual": float(np.corrcoef(D.base, D.am)[0, 1]), "gamegpt_vs_espn_prob": float(np.corrcoef(D.sm, D.espn)[0, 1])},
       "totals": {"sim_mean": float(D.st.mean()), "actual_mean": float(D.atot.mean()), "rmse": rm(D.st - D.atot), "corr": float(np.corrcoef(D.st, D.atot)[0, 1])}}
print(json.dumps(res, indent=1)); json.dump(res, open("eval_espn.json", "w"), indent=1)
