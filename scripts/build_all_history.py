"""Build the Pattern Lab's historical games files, one per sport, in one shared format.

Usage: python3 -I build_all.py <hist_dir> <mbb_schedule_dir> <out_dir>
Every game is one row from the home team's side. Missing values are null.
Columns: day (days after t0), se (season index), lg (league index), h/a (team index),
hs/as (final score), neu (neutral site), po (playoff), spr (home spread), sph/spa (spread
prices), tot (total), op/up (over/under prices), mlh/mla/mld (moneylines, American),
rh/ra (days since each team's previous game, capped at 10).
"""
import sys, os, re, json, difflib
from functools import lru_cache
import pandas as pd
import numpy as np

HIST, SCHED, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(OUT, exist_ok=True)
T0 = pd.Timestamp("2006-01-01")
COLS = ["day", "se", "lg", "h", "a", "hs", "as", "neu", "po", "spr", "sph", "spa", "tot", "op", "up", "mlh", "mla", "mld", "rh", "ra"]


def num(x, nd=1):
    if x is None:
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(f):
        return None
    return round(f, nd) if nd else int(round(f))


def dec_to_us(d):
    d = num(d, 4)
    if d is None or d <= 1.0:
        return None
    return int(round((d - 1) * 100)) if d >= 2 else int(round(-100 / (d - 1)))


def add_rest(df, team_cols=("h", "a"), date_col="date", key="season"):
    """Days since each team's previous game in the same season (from the full schedule df)."""
    rows = []
    for side in team_cols:
        rows.append(pd.DataFrame({"idx": df.index, "team": df[side], "date": df[date_col], "season": df[key], "side": side}))
    long = pd.concat(rows).sort_values(["season", "team", "date"])
    long["prev"] = long.groupby(["season", "team"])["date"].shift(1)
    long["rest"] = (long["date"] - long["prev"]).dt.days.clip(upper=10)
    for side in team_cols:
        part = long[long.side == side].set_index("idx")["rest"]
        df["r" + side] = part.reindex(df.index)
    return df


def write(sport, label, about, games, seasons_order, leagues=None):
    games = games.sort_values("date").reset_index(drop=True)
    teams = sorted(set(games["home"]) | set(games["away"]))
    tix = {t: i for i, t in enumerate(teams)}
    leagues = leagues or [label]
    lix = {l: i for i, l in enumerate(leagues)}
    six = {s: i for i, s in enumerate(seasons_order)}
    cols = {c: [] for c in COLS}
    for r in games.itertuples(index=False):
        g = r._asdict()
        cols["day"].append(int((g["date"] - T0).days))
        cols["se"].append(six[g["season_label"]])
        cols["lg"].append(lix[g.get("league", label)] if "league" in g else 0)
        cols["h"].append(tix[g["home"]]); cols["a"].append(tix[g["away"]])
        cols["hs"].append(num(g["hs"], 0)); cols["as"].append(num(g["as_"], 0))
        cols["neu"].append(int(bool(g.get("neu", 0)))); cols["po"].append(int(bool(g.get("po", 0))))
        cols["spr"].append(num(g.get("spr")))
        cols["sph"].append(num(g.get("sph"), 0)); cols["spa"].append(num(g.get("spa"), 0))
        cols["tot"].append(num(g.get("tot")))
        cols["op"].append(num(g.get("op"), 0)); cols["up"].append(num(g.get("up"), 0))
        cols["mlh"].append(num(g.get("mlh"), 0)); cols["mla"].append(num(g.get("mla"), 0)); cols["mld"].append(num(g.get("mld"), 0))
        cols["rh"].append(num(g.get("rh"), 0)); cols["ra"].append(num(g.get("ra"), 0))
    used = sorted(set(cols["se"]))
    out = {"sport": sport, "label": label, "about": about, "t0": T0.strftime("%Y-%m-%d"),
           "teams": teams, "leagues": leagues, "seasons": seasons_order, "n": len(games), "cols": cols}
    path = os.path.join(OUT, f"{sport}.json")
    with open(path, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    cover = games.dropna(subset=["spr"])
    hc = ((cover.hs - cover.as_ + cover.spr) > 0).mean() if len(cover) else float("nan")
    corr = np.corrcoef(-cover.spr, cover.hs - cover.as_)[0, 1] if len(cover) > 10 else float("nan")
    print(f"{sport}: {len(games)} games, {os.path.getsize(path)//1024} KB, seasons {seasons_order[used[0]]}..{seasons_order[used[-1]]}, "
          f"spread rows {len(cover)}, home cover {hc:.3f}, corr(-spread, margin) {corr:.2f}")


# ---------------- NBA and NHL (one row per team per game) ----------------
def team_rows_sport(name, label, file, use_spread, about, first_season):
    d = pd.read_csv(file, low_memory=False)
    d["date"] = pd.to_datetime(d["date"])
    # pair the two rows of each game
    d = d.sort_values(["game_id", "home_away"])
    homes = d[d.home_away == "H"].set_index("game_id")
    aways = d[d.home_away == "A"].set_index("game_id")
    neut = d[d.home_away == "N"]
    nh = neut.groupby("game_id").nth(0).set_index("game_id") if len(neut) else neut
    na = neut.groupby("game_id").nth(1).set_index("game_id") if len(neut) else neut
    H = pd.concat([homes, nh]); A = pd.concat([aways, na])
    g = H.join(A[["team", "score_for", "moneyline"]], rsuffix="_a", how="inner")
    g = g.reset_index()
    sched = pd.DataFrame({"date": g["date"], "h": g["team"], "a": g["team_a"], "season": g["season"]})
    sched = add_rest(sched)
    games = pd.DataFrame({
        "date": g["date"], "season_label": g["season_label"], "home": g["team"], "away": g["team_a"],
        "hs": g["score_for"], "as_": g["score_for_a"], "neu": (g["home_away"] == "N").astype(int),
        "po": (g["game_type"] == "playoff").astype(int),
        "spr": g["line"] if use_spread else np.nan, "sph": np.nan, "spa": np.nan,
        "tot": g["total_line"], "op": np.nan, "up": np.nan,
        "mlh": g["moneyline"], "mla": g["moneyline_a"], "mld": np.nan,
        "rh": sched["rh"], "ra": sched["ra"], "season": g["season"]})
    games = games[(games.season >= first_season) & (games[["spr", "tot", "mlh"]].notna().any(axis=1))]
    seasons = sorted(games.season_label.unique())
    write(name, label, about, games, seasons)


team_rows_sport("nba", "NBA", f"{HIST}/ethanbell528-cmd_fda-project-1/data/nba.csv", True,
                "NBA 2007-08 to 2025-26 (regular season and playoffs). Closing spread and total for every season; moneylines through 2021-22. Spread and total prices not in the source: -110 assumed. Source: ethanbell528-cmd/fda-project-1.", 2007)
team_rows_sport("nhl", "NHL", f"{HIST}/ethanbell528-cmd_fda-project-1/data/nhl.csv", False,
                "NHL 2007-08 to 2022-23. Closing moneylines and totals (total prices not in the source: -110 assumed). Puck lines left out because their prices are missing. Source: ethanbell528-cmd/fda-project-1.", 2007)

# ---------------- NFL ----------------
nfl = pd.read_csv(f"{HIST}/nflverse_nfldata/data/games.csv", low_memory=False)
nfl = nfl[(nfl.season >= 2006) & nfl.home_score.notna()].copy()
nfl["date"] = pd.to_datetime(nfl["gameday"])
games = pd.DataFrame({
    "date": nfl["date"], "season_label": nfl["season"].astype(str), "home": nfl["home_team"], "away": nfl["away_team"],
    "hs": nfl["home_score"], "as_": nfl["away_score"], "neu": (nfl["location"] == "Neutral").astype(int),
    "po": (nfl["game_type"] != "REG").astype(int),
    "spr": -nfl["spread_line"], "sph": nfl["home_spread_odds"], "spa": nfl["away_spread_odds"],
    "tot": nfl["total_line"], "op": nfl["over_odds"], "up": nfl["under_odds"],
    "mlh": nfl["home_moneyline"], "mla": nfl["away_moneyline"], "mld": np.nan,
    "rh": nfl["home_rest"].clip(upper=10), "ra": nfl["away_rest"].clip(upper=10)})
write("nfl", "NFL", "NFL 2006 to 2026 (regular season and playoffs). Closing spread, total and moneyline with prices where the source has them; rest days from nflverse. Source: nflverse/nfldata.",
      games, sorted(games.season_label.unique()))

# ---------------- College football ----------------
PRIO = ["DraftKings", "ESPN Bet", "Bovada", "consensus", "William Hill (New Jersey)", "Caesars", "teamrankings", "numberfire"]
cg, cl = [], []
for y in range(2021, 2027):
    gp, lp = f"{HIST}/matthewrichey3317_cfb-data/data/games_{y}.csv", f"{HIST}/matthewrichey3317_cfb-data/data/lines_{y}.csv"
    if os.path.exists(gp): cg.append(pd.read_csv(gp, low_memory=False))
    if os.path.exists(lp): cl.append(pd.read_csv(lp, low_memory=False))
cg = pd.concat(cg); cl = pd.concat(cl)
cg["date"] = pd.to_datetime(cg["startDate"], utc=True).dt.tz_convert("America/Chicago").dt.tz_localize(None).dt.normalize()
sched = add_rest(pd.DataFrame({"date": cg["date"].values, "h": cg["homeTeam"].values, "a": cg["awayTeam"].values, "season": cg["season"].values}))
cg = cg.reset_index(drop=True); cg["rh"] = sched["rh"].values; cg["ra"] = sched["ra"].values
gi = cg.set_index("id")
rows = []
for r in cl.itertuples(index=False):
    try:
        lines = json.loads(r.lines) if isinstance(r.lines, str) else []
    except Exception:
        lines = []
    pick = None
    for p in PRIO:
        pick = next((x for x in lines if x.get("provider") == p and x.get("spread") is not None), None)
        if pick: break
    if pick is None:
        pick = next((x for x in lines if x.get("spread") is not None), None)
    if pick is None or pd.isna(r.homeScore) or r.gameId not in gi.index:
        continue
    gg = gi.loc[r.gameId]
    if isinstance(gg, pd.DataFrame): gg = gg.iloc[0]
    rows.append({"date": gg["date"], "season_label": str(r.season), "home": r.homeTeam, "away": r.awayTeam,
                 "hs": r.homeScore, "as_": r.awayScore, "neu": int(bool(gg["neutralSite"])), "po": int(r.seasonType == "postseason"),
                 "spr": pick.get("spread"), "sph": np.nan, "spa": np.nan, "tot": pick.get("overUnder"), "op": np.nan, "up": np.nan,
                 "mlh": pick.get("homeMoneyline"), "mla": pick.get("awayMoneyline"), "mld": np.nan, "rh": gg["rh"], "ra": gg["ra"]})
games = pd.DataFrame(rows).drop_duplicates(subset=["date", "home", "away"])
write("cfb", "College football", "College football 2021 to 2026 (FBS and FCS games with a posted line). Closing spread and total from one book per game (DraftKings first, then ESPN Bet, Bovada, consensus); moneylines where listed; -110 assumed for spreads and totals. Source: matthewrichey3317/cfb-data (CollegeFootballData).",
      games, sorted(games.season_label.unique()))

# ---------------- Soccer ----------------
LG = {"premier-league": "Premier League", "la-liga": "La Liga", "serie-a": "Serie A", "bundesliga": "Bundesliga", "ligue-1": "Ligue 1"}
rows = []
for key, lname in LG.items():
    for code, lab in [("2122", "2021-22"), ("2223", "2022-23"), ("2324", "2023-24"), ("2425", "2024-25"), ("2526", "2025-26")]:
        p = f"{HIST}/huhao930422-debug_football-odds-mirror/data/{key}/season-{code}.csv"
        if not os.path.exists(p): continue
        s = pd.read_csv(p, low_memory=False, encoding="latin-1")
        s = s[s.FTHG.notna()]
        for r in s.to_dict("records"):
            dt = pd.to_datetime(r["Date"], dayfirst=True, errors="coerce")
            if pd.isna(dt): continue
            h = r.get("PSCH") if pd.notna(r.get("PSCH")) else r.get("AvgCH")
            dr = r.get("PSCD") if pd.notna(r.get("PSCD")) else r.get("AvgCD")
            a = r.get("PSCA") if pd.notna(r.get("PSCA")) else r.get("AvgCA")
            ov = r.get("PC>2.5") if pd.notna(r.get("PC>2.5")) else r.get("AvgC>2.5")
            un = r.get("PC<2.5") if pd.notna(r.get("PC<2.5")) else r.get("AvgC<2.5")
            ah = r.get("AHCh")
            ahh = r.get("PCAHH") if pd.notna(r.get("PCAHH")) else r.get("AvgCAHH")
            aha = r.get("PCAHA") if pd.notna(r.get("PCAHA")) else r.get("AvgCAHA")
            spr = ah if (pd.notna(ah) and float(ah) * 2 == round(float(ah) * 2)) else np.nan  # whole and half lines only
            rows.append({"date": dt, "season_label": lab, "league": lname, "home": r["HomeTeam"], "away": r["AwayTeam"],
                         "hs": r["FTHG"], "as_": r["FTAG"], "neu": 0, "po": 0,
                         "spr": spr, "sph": dec_to_us(ahh) if pd.notna(spr) else None, "spa": dec_to_us(aha) if pd.notna(spr) else None,
                         "tot": 2.5 if pd.notna(ov) else np.nan, "op": dec_to_us(ov), "up": dec_to_us(un),
                         "mlh": dec_to_us(h), "mla": dec_to_us(a), "mld": dec_to_us(dr), "rh": np.nan, "ra": np.nan})
games = pd.DataFrame(rows)
write("soccer", "Soccer", "Premier League, La Liga, Serie A, Bundesliga and Ligue 1, 2021-22 to 2025-26. Pinnacle closing odds (market average when missing): 3-way moneyline, Over/Under 2.5 goals, and Asian handicap (whole and half-goal lines only). Moneylines are 3-way: a draw loses a home or away bet. Source: football-data.co.uk via huhao930422-debug/football-odds-mirror.",
      games, ["2021-22", "2022-23", "2023-24", "2024-25", "2025-26"], leagues=list(LG.values()))

# ---------------- College basketball ----------------
def norm(s):
    s = str(s).lower().replace("&", " and ").replace("saint ", "st ").replace("state", "st").replace("university", "")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return " ".join(s.split())


@lru_cache(maxsize=None)
def sim(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


sch = []
for yr in range(2016, 2025):
    p = f"{SCHED}/mbb_schedule_{yr}.parquet"
    if not os.path.exists(p): continue
    s = pd.read_parquet(p, columns=["game_date", "status_type_completed", "neutral_site", "home_location", "away_location", "home_short_display_name", "away_short_display_name", "home_score", "away_score", "season_type"])
    s = s[s.status_type_completed == True].copy()
    s["season"] = yr
    sch.append(s)
sch = pd.concat(sch, ignore_index=True)
sch["date"] = pd.to_datetime(sch["game_date"].astype(str).str[:10])
sched = add_rest(pd.DataFrame({"date": sch["date"], "h": sch["home_location"], "a": sch["away_location"], "season": sch["season"]}))
sch["rh"] = sched["rh"]; sch["ra"] = sched["ra"]
sch["hn"] = [(norm(a), norm(b)) for a, b in zip(sch.home_location, sch.home_short_display_name)]
sch["an"] = [(norm(a), norm(b)) for a, b in zip(sch.away_location, sch.away_short_display_name)]
by_date = {d: g for d, g in sch.groupby(sch["date"].dt.strftime("%Y-%m-%d"))}
cov = pd.read_csv(f"{HIST}/ps/data/spreads_and_totals.csv")
cov = cov[(cov.game_date >= "2015-11-01") & (cov.game_date <= "2024-04-10") & cov.spread.notna()]
rows, miss = [], 0
for r in cov.itertuples(index=False):
    d0 = pd.Timestamp(r.game_date)
    hn, an = norm(r.home_team), norm(r.away_team)
    best, bs = None, 0.0
    for dd in (d0, d0 + pd.Timedelta(days=1), d0 - pd.Timedelta(days=1)):
        g = by_date.get(dd.strftime("%Y-%m-%d"))
        if g is None: continue
        for e in g.itertuples(index=False):
            sc = min(max(sim(hn, x) for x in e.hn), max(sim(an, x) for x in e.an))
            if sc > bs: best, bs = e, sc
    if best is None or bs < 0.72:
        miss += 1; continue
    sl = f"{best.season-1}-{str(best.season)[2:]}"
    rows.append({"date": best.date, "season_label": sl, "home": best.home_location, "away": best.away_location,
                 "hs": best.home_score, "as_": best.away_score, "neu": int(bool(best.neutral_site)), "po": int(best.season_type == 3),
                 "spr": r.spread, "sph": np.nan, "spa": np.nan, "tot": r.total, "op": np.nan, "up": np.nan,
                 "mlh": np.nan, "mla": np.nan, "mld": np.nan, "rh": best.rh, "ra": best.ra})
games = pd.DataFrame(rows).drop_duplicates(subset=["date", "home", "away"])
print("cbb unmatched spread rows:", miss)
write("cbb", "College basketball", "College basketball 2015-16 to 2023-24. Closing spreads and totals from Covers (zachmayer/point_spreads; may not be exact closes) matched by team name and date to final scores from sportsdataverse hoopR-mbb-data; rows that could not be matched were dropped. -110 assumed. Rest days from the full ESPN schedule.",
      games, sorted(games.season_label.unique()))
