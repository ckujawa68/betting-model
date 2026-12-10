import json, glob, sys, csv
import numpy as np
rows = []
for f in sorted(glob.glob("sims_[a-z].json")):
    rows += json.load(open(f))["games"]
bf = {r["espn_id"]: r for r in csv.DictReader(open(sys.argv[1])) if r["season"] == "2025-26"}
M = []
for g in rows:
    b = bf.get(str(g["game_id"]))
    if not b or not b["close_home_spread"] or not b["close_total"]:
        continue
    M.append((g["actual_margin"], g["sim_margin_mean"], -float(b["close_home_spread"]), g["actual_total"], g["sim_total_mean"], float(b["close_total"]),
              g["sim_margin_sd"], g["sim_home_win"], float(b["close_home_spread"]), np.array(g["sim_margins"])))
A = np.array([m[:9] for m in M], float)
am, sm, mm, at, st, mt = A[:, 0], A[:, 1], A[:, 2], A[:, 3], A[:, 4], A[:, 5]
rm = lambda e: float(np.sqrt(np.mean(e ** 2)))
res = {"games_simulated": len(rows), "games_with_market": len(M),
       "margin": {"rmse_gamegpt": rm(sm - am), "rmse_market": rm(mm - am), "rmse_blend_50_50": rm((sm + mm) / 2 - am),
                  "corr_gamegpt_vs_market": float(np.corrcoef(sm, mm)[0, 1]), "corr_gamegpt_vs_actual": float(np.corrcoef(sm, am)[0, 1]),
                  "corr_market_vs_actual": float(np.corrcoef(mm, am)[0, 1]), "mean_sim_sd": float(A[:, 6].mean()), "actual_sd_of_errors_vs_market": float(np.std(am - mm))},
       "total": {"rmse_gamegpt": rm(st - at), "rmse_market": rm(mt - at), "mean_sim_total": float(st.mean()), "mean_actual_total": float(at.mean()), "mean_market_total": float(mt.mean()),
                 "corr_gamegpt_vs_market": float(np.corrcoef(st, mt)[0, 1])}}
# would siding with GameGPT against the spread have covered? (learning only)
gap = sm - mm
side_home = gap > 0
cov = np.where(side_home, am + A[:, 8] > 0, am + A[:, 8] < 0); push = am + A[:, 8] == 0
big = np.abs(gap) >= 4
res["vs_spread"] = {"all": [int(cov[~push].sum()), int((~push).sum())], "gap4plus": [int(cov[~push & big].sum()), int((~push & big).sum())]}
# calibration of the simulated margin distribution: share of actual margins inside the sim 25-75% range
inside = [np.percentile(m[9], 25) <= m[0] <= np.percentile(m[9], 75) for m in M]
res["margin"]["share_actual_in_sim_middle_half"] = float(np.mean(inside))
print(json.dumps(res, indent=1))
json.dump(res, open("eval_results.json", "w"), indent=1)
