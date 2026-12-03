"""Nightly college basketball model run.

Refits the ratings model (sports/cbb/run_live.py) on the latest hoopR box scores and writes fair lines
for today and the next 2 days, with ESPN display names and start times so they can be matched to odds.
Usage: python engine/cbb_model.py <hoopR mbb dir> [asof YYYY-MM-DD]
"""
import datetime as dt
import os
import subprocess
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, read_json, today_ct, write_json, now_utc  # noqa: E402

MODEL_ID = "cbb-ratings-v1"


def season_for(d):
    """ESPN season number: the year the season ends (2027 = 2026-27)."""
    return d.year + 1 if d.month >= 7 else d.year


def main(base, asof):
    S = season_for(asof)
    tmp = path("sports", "cbb", ".live_tmp.json")
    r = subprocess.run([sys.executable, path("sports", "cbb", "run_live.py"), base, str(S - 1), str(S), str(asof), tmp],
                       capture_output=True, text=True)
    print(r.stdout.strip()[:2000])
    if r.returncode != 0:
        print(r.stderr[-3000:])
        write_json(path("sports", "cbb", "status.json"), {"lastRun": now_utc().isoformat(timespec="minutes"), "ok": False,
                                                         "error": r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "unknown"})
        sys.exit(1)
    out = read_json(tmp)
    os.remove(tmp)
    sc = pd.read_parquet(f"{base}/schedules/parquet/mbb_schedule_{S}.parquet")
    sc = sc.set_index("game_id")
    fair = []
    for g in out["fair"]:
        gid = g["gameId"]
        row = sc.loc[gid] if gid in sc.index else None
        if row is not None and isinstance(row, pd.DataFrame):
            row = row.iloc[0]
        fair.append({
            **g,
            "homeName": str(row["home_display_name"]) if row is not None else g["home"],
            "awayName": str(row["away_display_name"]) if row is not None else g["away"],
            "startUtc": str(row["start_date"]) if row is not None else None,
        })
    meta = {"model": MODEL_ID, "asof": out["asof"], "gamesUsed": out["gamesUsed"], "hca": out["hca"],
            "builtAt": now_utc().isoformat(timespec="minutes")}
    write_json(path("sports", "cbb", "fair_lines", f"{asof}.json"), {**meta, "fair": fair})
    write_json(path("sports", "cbb", "fair_lines_latest.json"), fair)
    write_json(path("sports", "cbb", "ratings_latest.json"), {"asOf": out["asof"], "gamesUsed": out["gamesUsed"],
                                                              "hca": out["hca"], "ratings": out["ratings"]})
    write_json(path("sports", "cbb", "status.json"), {"lastRun": meta["builtAt"], "ok": True, "model": MODEL_ID,
                                                     "asof": out["asof"], "gamesUsed": out["gamesUsed"],
                                                     "teams": len(out["ratings"]), "fairLines": len(fair),
                                                     "role": "second opinion and model-only track; not a real-pick trigger"})
    print(f"fair lines: {len(fair)} games, {sum(1 for f in fair if f['startUtc'])} with start times")


if __name__ == "__main__":
    base = sys.argv[1]
    asof = dt.date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else today_ct()
    main(base, asof)
