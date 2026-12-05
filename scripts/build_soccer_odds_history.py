"""Build the soccer odds history (opening and closing prices) for the hypothesis lab from the Kaggle
"Football Odds Movements 2018-2026" set (archangel0x01): matches.parquet + match_closing.parquet.

The source's license is not stated, so the output goes to the PRIVATE data repo (checked out as private/ by the
nightly workflow), never into this public repo.
  python scripts/build_soccer_odds_history.py <folder with the two parquet files> private/history/soccer_odds.json
Club competitions only (national-team friendlies, qualifiers and the Nations League are dropped). Prices are
Pinnacle's (Bet365, then the mean of the other books, when Pinnacle is missing), converted to American odds.
Seasons are labelled like "2024-25"; calendar-year leagues (MLS, J1, Brazil, Argentina...) map year Y to
"(Y-1)-Y", so the last season of every league lands in the same locked vault.
"""
import json
import sys

import numpy as np
import pandas as pd

DROP = ("INT-", "WCQ-", "UEFA-NL")
BOOKS = ["Pinnacle", "Bet365", "SBOBET", "Singbet"]


def american(d):
    d = np.asarray(d, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(np.isnan(d) | (d <= 1), np.nan, np.where(d >= 2, (d - 1) * 100, -100 / (d - 1))).round(0)


def season_label(s):
    s = str(s)
    if "-" in s:
        a, b = s.split("-")[:2]
        return f"{a}-{b[-2:]}"
    y = int(s)
    return f"{y - 1}-{str(y)[-2:]}"


def pick(c, col):
    """Pinnacle's value, else Bet365's, else the mean of the others."""
    w = c.pivot_table(index="match_id", columns="bookmaker", values=col)
    out = w.get("Pinnacle", pd.Series(np.nan, index=w.index))
    for b in BOOKS[1:]:
        if b in w:
            out = out.fillna(w[b])
    return out


def novig_home(h, d, a):
    inv = 1 / np.vstack([h, d, a])
    return inv[0] / inv.sum(axis=0)


def build(folder, out):
    m = pd.read_parquet(f"{folder}/matches.parquet")
    c = pd.read_parquet(f"{folder}/match_closing.parquet")
    m = m[~m.comp_key.str.startswith(DROP) & m.ft_home.notna()].copy()
    cols = {}
    for w in ("open", "close"):
        for o in ("home", "draw", "away"):
            cols[f"{w}_{o}"] = pick(c, f"{w}_1x2_{o}")
        for k in ("ah_line", "ah_home", "ah_away", "ou_line", "ou_over", "ou_under"):
            cols[f"{w}_{k}"] = pick(c, f"{w}_{k}")
    p = pd.DataFrame(cols)
    d = m.set_index("match_id").join(p, how="left")
    d["date"] = pd.to_datetime(d.kickoff_utc, utc=True).dt.tz_convert("America/Chicago").dt.tz_localize(None).dt.normalize()
    d["season"] = d.season.map(season_label)
    d = d.sort_values("date")
    t0 = d.date.min()
    teams = sorted(set(d.home_team) | set(d.away_team))
    seasons = sorted(d.season.unique())
    leagues = sorted(d.league_name.unique())
    ti, si, li = ({v: i for i, v in enumerate(x)} for x in (teams, seasons, leagues))

    def col(x, nd=4):
        return [None if pd.isna(v) else (round(float(v), nd) if isinstance(v, float) else int(v)) for v in x]
    st = d.stage.fillna("")
    knockout = st.str.contains(r"final|playoff|play-off|knockout|round of|1/8|1/16|semi|quarter", case=False) & ~st.str.contains("league", case=False)
    data = {
        "source": "Kaggle archangel0x01/football-odds-movements-2018-2026 (Pinnacle first); private, license not stated",
        "t0": str(t0.date()), "n": len(d), "teams": teams, "seasons": seasons, "leagues": leagues,
        "cols": {
            "day": col((d.date - t0).dt.days), "se": [si[s] for s in d.season], "lg": [li[x] for x in d.league_name],
            "h": [ti[x] for x in d.home_team], "a": [ti[x] for x in d.away_team],
            "hs": col(d.ft_home), "as": col(d.ft_away), "neu": col(d.neutral.fillna(0)), "po": col(knockout.astype(int)),
            "spr": col(d.close_ah_line, 2), "sph": col(american(d.close_ah_home)), "spa": col(american(d.close_ah_away)),
            "tot": col(d.close_ou_line, 2), "op": col(american(d.close_ou_over)), "up": col(american(d.close_ou_under)),
            "mlh": col(american(d.close_home)), "mla": col(american(d.close_away)), "mld": col(american(d.close_draw)),
            "ospr": col(d.open_ah_line, 2), "otot": col(d.open_ou_line, 2),
            "omlh": col(american(d.open_home)), "omla": col(american(d.open_away)),
            "ohp": col(novig_home(d.open_home, d.open_draw, d.open_away)),
            "chp": col(novig_home(d.close_home, d.close_draw, d.close_away)),
        },
    }
    with open(out, "w") as fh:
        json.dump(data, fh, separators=(",", ":"))
    print(f"{len(d):,} club matches, {len(leagues)} competitions, seasons {seasons[0]} to {seasons[-1]} -> {out}")


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2])
