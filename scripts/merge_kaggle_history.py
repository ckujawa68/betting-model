"""Merge three Kaggle datasets into the Pattern Lab history files and save the rest as extras.

Usage: python3 -I scripts/merge_kaggle_history.py <archive3_dir> <archive4_dir> <archive5_dir> <archive6_dir>
  archive3: archangel0x01/nba-nhl-and-college-basketball-results-and-odds (games.csv: results + average
            closing decimal moneylines across the books on the results page; moneyline only)
  archive4: minmaxer/nhl-closing-odds-2025-26 (nhl_2025_26_closing_odds.csv: consensus open and close)
  archive5: caseydurfee/mgm-grand-nba-betting-data (all_odds.csv: MGM spread/total/moneyline + bet splits)
  archive6: tobycrabtree/nfl-scores-and-betting-data (spreadspoke_scores.csv: NFL results, lines, weather)
What it changes:
  data/history/nhl.json  adds 2023-24, 2024-25 and 2025-26 (moneylines from archive3, totals for 2025-26 from archive4)
  data/history/nba.json  fills moneylines for 2022-23 onward (MGM first, else archive3 average) and spread/total
                         prices where MGM's line equals the history line
  private/history/extras/ (private data repo)   nhl_open_close_2025_26.csv, nba_mgm_splits.csv, nfl_spreadspoke_weather.csv (kept apart:
                         the history format has no columns for opening lines, bet splits or weather)
College basketball in archive3 is moneyline-only and patchy after 2021-22, so it is not merged.
"""
import json, os, sys
import numpy as np
import pandas as pd

A3, A4, A5, A6 = sys.argv[1:5]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HIST = os.path.join(ROOT, "data", "history")
EXTRA = os.path.join("private", "history", "extras")   # licenses not stated: private data repo only
os.makedirs(EXTRA, exist_ok=True)

NHL = {"Anaheim Ducks": "ANA", "Arizona Coyotes": "ARI", "Boston Bruins": "BOS", "Buffalo Sabres": "BUF",
       "Carolina Hurricanes": "CAR", "Columbus Blue Jackets": "CBJ", "Calgary Flames": "CGY", "Chicago Blackhawks": "CHI",
       "Colorado Avalanche": "COL", "Dallas Stars": "DAL", "Detroit Red Wings": "DET", "Edmonton Oilers": "EDM",
       "Florida Panthers": "FLA", "Los Angeles Kings": "LAK", "Minnesota Wild": "MIN", "Montreal Canadiens": "MTL",
       "New Jersey Devils": "NJD", "Nashville Predators": "NSH", "New York Islanders": "NYI", "New York Rangers": "NYR",
       "Ottawa Senators": "OTT", "Philadelphia Flyers": "PHI", "Pittsburgh Penguins": "PIT", "Seattle Kraken": "SEA",
       "San Jose Sharks": "SJS", "St. Louis Blues": "STL", "Tampa Bay Lightning": "TBL", "Toronto Maple Leafs": "TOR",
       "Vancouver Canucks": "VAN", "Vegas Golden Knights": "VGK", "Winnipeg Jets": "WPG", "Washington Capitals": "WSH",
       "Utah Hockey Club": "UTA", "Utah Mammoth": "UTA", "Utah HC": "UTA"}
NBA_FULL = {"Atlanta Hawks": "ATL", "Brooklyn Nets": "BKN", "Boston Celtics": "BOS", "Charlotte Hornets": "CHA",
            "Chicago Bulls": "CHI", "Cleveland Cavaliers": "CLE", "Dallas Mavericks": "DAL", "Denver Nuggets": "DEN",
            "Detroit Pistons": "DET", "Golden State Warriors": "GSW", "Houston Rockets": "HOU", "Indiana Pacers": "IND",
            "Los Angeles Clippers": "LAC", "Los Angeles Lakers": "LAL", "Memphis Grizzlies": "MEM", "Miami Heat": "MIA",
            "Milwaukee Bucks": "MIL", "Minnesota Timberwolves": "MIN", "New Orleans Pelicans": "NOP", "New York Knicks": "NYK",
            "Oklahoma City Thunder": "OKC", "Orlando Magic": "ORL", "Philadelphia 76ers": "PHI", "Phoenix Suns": "PHX",
            "Portland Trail Blazers": "POR", "Sacramento Kings": "SAC", "San Antonio Spurs": "SAS", "Toronto Raptors": "TOR",
            "Utah Jazz": "UTA", "Washington Wizards": "WAS"}
NBA_MGM = {"Atlanta": "ATL", "Boston": "BOS", "Brooklyn": "BKN", "Charlotte": "CHA", "Chicago": "CHI", "Cleveland": "CLE",
           "Dallas": "DAL", "Denver": "DEN", "Detroit": "DET", "Golden State": "GSW", "Houston": "HOU", "Indiana": "IND",
           "LA Clippers": "LAC", "LA Lakers": "LAL", "Memphis": "MEM", "Miami": "MIA", "Milwaukee": "MIL", "Minnesota": "MIN",
           "New Orleans": "NOP", "New York": "NYK", "Oklahoma City": "OKC", "Orlando": "ORL", "Philadelphia": "PHI",
           "Phoenix": "PHX", "Portland": "POR", "Sacramento": "SAC", "San Antonio": "SAS", "Toronto": "TOR", "Utah": "UTA",
           "Washington": "WAS"}


def dec_to_us(d):
    try:
        d = float(d)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(d) or d <= 1.0:
        return None
    return int(round((d - 1) * 100)) if d >= 2 else int(round(-100 / (d - 1)))


def us(x):
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return int(round(f)) if np.isfinite(f) and abs(f) >= 100 else None


def load(sport):
    d = json.load(open(os.path.join(HIST, f"{sport}.json")))
    df = pd.DataFrame(d["cols"])
    t0 = pd.Timestamp(d["t0"])
    df["date"] = t0 + pd.to_timedelta(df["day"], unit="D")
    df["home"] = [d["teams"][i] for i in df["h"]]
    df["away"] = [d["teams"][i] for i in df["a"]]
    df["season"] = [d["seasons"][i] for i in df["se"]]
    return d, df


def save(sport, d, df, about):
    df = df.sort_values(["date", "home"]).reset_index(drop=True)
    teams = sorted(set(df["home"]) | set(df["away"]))
    tix = {t: i for i, t in enumerate(teams)}
    seasons = sorted(set(df["season"]))
    six = {s: i for i, s in enumerate(seasons)}
    t0 = pd.Timestamp(d["t0"])
    df["day"] = (df["date"] - t0).dt.days
    df["h"] = df["home"].map(tix)
    df["a"] = df["away"].map(tix)
    df["se"] = df["season"].map(six)
    cols = {}
    for c in d["cols"]:
        vals = []
        for v in df[c].tolist():
            if v is None or (isinstance(v, float) and not np.isfinite(v)):
                vals.append(None)
            elif c in ("spr", "tot"):
                vals.append(round(float(v), 1))
            else:
                vals.append(int(v))
        cols[c] = vals
    out = dict(d)
    out.update(about=about, teams=teams, seasons=seasons, n=len(df), cols=cols)
    with open(os.path.join(HIST, f"{sport}.json"), "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"{sport}: {len(df)} games, seasons {seasons[0]}..{seasons[-1]}")


def rest(df):
    """Days since each team's previous game in the same season, capped at 10."""
    long = pd.concat([pd.DataFrame({"i": df.index, "t": df[s], "d": df["date"], "se": df["season"], "side": s})
                      for s in ("home", "away")]).sort_values(["se", "t", "d"])
    long["r"] = (long["d"] - long.groupby(["se", "t"])["d"].shift(1)).dt.days.clip(upper=10)
    for s, col in (("home", "rh"), ("away", "ra")):
        part = long[long.side == s].set_index("i")["r"]
        df[col] = part.reindex(df.index)
    return df


g3 = pd.read_csv(os.path.join(A3, "games.csv"))
g3["date"] = pd.to_datetime(g3["date"])

def nhl_ml_from_3way(h, d, a, vig=0.024):
    """archive3's NHL averages are 3-way regulation prices (home, draw, away), not moneylines. Turn them into a
    moneyline including overtime: remove the margin, give the home side half of the draw (overtime and shootouts are
    close to a coin flip), then re-price both sides with a typical 2.4% two-way margin (the older NHL history's average)."""
    try:
        ih, idr, ia = 1 / float(h), 1 / float(d), 1 / float(a)
    except (TypeError, ValueError, ZeroDivisionError):
        return None, None
    if not all(np.isfinite([ih, idr, ia])):
        return None, None
    s = ih + idr + ia
    ph = (ih + idr / 2) / s
    pa = 1 - ph
    def price(p):
        p = p * (1 + vig)
        return int(round(-100 * p / (1 - p))) if p >= 0.5 else int(round(100 * (1 - p) / p))
    return price(ph), price(pa)


# ---------------- NHL ----------------
d, nhl = load("nhl")
new = g3[(g3.competition == "NHL") & g3.season.isin(["2022-23", "2023-24", "2024-25", "2025-26"])].copy()
new = new[new.home_team.isin(NHL) & new.away_team.isin(NHL)]
new["home"], new["away"] = new.home_team.map(NHL), new.away_team.map(NHL)
o4 = pd.read_csv(os.path.join(A4, "nhl_2025_26_closing_odds.csv"))
o4["date"] = pd.to_datetime(o4["date_et"])
o4 = o4[o4.home_team.isin(NHL) & o4.away_team.isin(NHL)]
o4["home"], o4["away"] = o4.home_team.map(NHL), o4.away_team.map(NHL)
tot = o4.set_index(["date", "home", "away"])["close_total"]
post = o4.set_index(["date", "home", "away"])["season_type"].eq("postseason")
rows = pd.DataFrame({
    "date": new["date"], "home": new["home"], "away": new["away"], "season": new["season"],
    "hs": new["home_score"], "as": new["away_score"], "lg": 0, "neu": 0,
    "po": [int(bool(post.get((r.date, r.home, r.away), False)) or (isinstance(r.round, str) and "play" in r.round.lower()))
           for r in new.itertuples()],
    "spr": None, "sph": None, "spa": None,
    "tot": [tot.get((r.date, r.home, r.away)) for r in new.itertuples()],
    "op": None, "up": None,
    "mlh": None, "mla": None, "mld": None,
})
ml = [nhl_ml_from_3way(h, d_, a_) for h, d_, a_ in zip(new["avg_home_odds"], new["avg_draw_odds"], new["avg_away_odds"])]
rows["mlh"] = [x[0] for x in ml]
rows["mla"] = [x[1] for x in ml]
rows = rows.dropna(subset=["hs", "as"]).reset_index(drop=True)
rows = rest(rows)
# 2022-23: the older source has only part of the season (with real moneylines and totals); keep its games and add the rest
# (the two sources can date a game a day apart because of time zones, so match within one day)
o = nhl[nhl.season == "2022-23"]
old2223 = {(dt + pd.Timedelta(days=k), h, a) for dt, h, a in zip(o["date"], o["home"], o["away"]) for k in (-1, 0, 1)}
rows = rows[~((rows.season == "2022-23") & np.array([(dt, h, a) in old2223 for dt, h, a in zip(rows["date"], rows["home"], rows["away"])]))]
rows = rest(rows.reset_index(drop=True))
keep = nhl[~nhl.season.isin(["2023-24", "2024-25", "2025-26"])]
nhl2 = pd.concat([keep, rows], ignore_index=True)
save("nhl", d, nhl2, "NHL 2007-08 to 2025-26. Closing moneylines and totals (total prices not in the source: -110 assumed). "
     "Puck lines left out because their prices are missing. Sources: ethanbell528-cmd/fda-project-1 through part of 2022-23; "
     "the rest of 2022-23 and 2023-24 on from Kaggle archangel0x01/nba-nhl-and-college-basketball-results-and-odds, whose "
     "prices are 3-way regulation averages, turned into approximate moneylines (home gets half the draw, 2.4% margin added); "
     "2025-26 totals from Kaggle minmaxer/nhl-closing-odds-2025-26 (consensus close). Treat 2022-23 on moneylines as approximate.")
pd.DataFrame({
    "date": o4.date_et, "season_type": o4.season_type, "home": o4.home, "away": o4.away, "home_score": o4.home_score,
    "away_score": o4.away_score, "overtime": o4.overtime, "bookmakers": o4.bookmakers,
    "open_home_win_prob": o4.open_home_win_prob, "close_home_win_prob": o4.close_home_win_prob,
    "open_spread_home": o4.open_spread_home, "close_spread_home": o4.close_spread_home,
    "close_home_cover_prob": o4.close_home_cover_prob, "open_total": o4.open_total, "close_total": o4.close_total,
    "close_over_prob": o4.close_over_prob,
}).to_csv(os.path.join(EXTRA, "nhl_open_close_2025_26.csv"), index=False)

# ---------------- NBA ----------------
d, nba = load("nba")
m = pd.read_csv(os.path.join(A5, "all_odds.csv")).drop(columns=[c for c in ["Unnamed: 0"] if c])
m["date"] = pd.to_datetime(m["game_date"].str[:10])
m["home"], m["away"] = m.home_team.map(NBA_MGM), m.away_team.map(NBA_MGM)
m = m.dropna(subset=["home", "away"])
mk = m.drop_duplicates(["date", "home", "away"]).set_index(["date", "home", "away"])
a = g3[(g3.competition == "NBA") & g3.home_team.isin(NBA_FULL) & g3.away_team.isin(NBA_FULL)].copy()
a["home"], a["away"] = a.home_team.map(NBA_FULL), a.away_team.map(NBA_FULL)
ak = a.drop_duplicates(["date", "home", "away"]).set_index(["date", "home", "away"])
filled_mgm = filled_avg = prices = 0
for i, r in nba.iterrows():
    key = (r["date"], r["home"], r["away"])
    # the history and the sources can disagree by a day (time zones), so also try the day before and after
    keys = [key, (r["date"] - pd.Timedelta(days=1), r["home"], r["away"]), (r["date"] + pd.Timedelta(days=1), r["home"], r["away"])]
    mr = next((mk.loc[k] for k in keys if k in mk.index), None)
    if mr is not None:
        if pd.isna(r["mlh"]) and us(mr["money_home_odds"]) and us(mr["money_away_odds"]):
            nba.at[i, "mlh"], nba.at[i, "mla"] = us(mr["money_home_odds"]), us(mr["money_away_odds"])
            filled_mgm += 1
        if pd.isna(r["sph"]) and pd.notna(r["spr"]) and abs(float(mr["spread_home_points"]) - float(r["spr"])) < 0.01:
            nba.at[i, "sph"], nba.at[i, "spa"] = us(mr["spread_home_odds"]), us(mr["spread_away_odds"])
            prices += 1
        if pd.isna(r["op"]) and pd.notna(r["tot"]) and abs(float(mr["total_over_points"]) - float(r["tot"])) < 0.01:
            nba.at[i, "op"], nba.at[i, "up"] = us(mr["total_over_odds"]), us(mr["total_under_odds"])
    if pd.isna(nba.at[i, "mlh"]):
        ar = next((ak.loc[k] for k in keys if k in ak.index), None)
        if ar is not None and dec_to_us(ar["avg_home_odds"]) and dec_to_us(ar["avg_away_odds"]):
            nba.at[i, "mlh"], nba.at[i, "mla"] = dec_to_us(ar["avg_home_odds"]), dec_to_us(ar["avg_away_odds"])
            filled_avg += 1
print(f"nba: moneylines filled from MGM {filled_mgm}, from the archive average {filled_avg}; spread prices from MGM {prices}")
save("nba", d, nba, "NBA 2007-08 to 2025-26 (regular season and playoffs). Closing spread and total for every season; "
     "moneylines through 2021-22 from ethanbell528-cmd/fda-project-1, then from MGM (Kaggle caseydurfee/mgm-grand-nba-betting-data, "
     "one pregame line per game) or, where MGM is missing, the average closing moneyline from Kaggle "
     "archangel0x01/nba-nhl-and-college-basketball-results-and-odds. Spread and total prices from MGM where its line matches; "
     "otherwise -110 assumed.")
m.drop(columns=["date", "home", "away"]).assign(home=m["home"], away=m["away"]).to_csv(
    os.path.join(EXTRA, "nba_mgm_splits.csv"), index=False)

# ---------------- NFL (extras only) ----------------
s = pd.read_csv(os.path.join(A6, "spreadspoke_scores.csv"))
s.to_csv(os.path.join(EXTRA, "nfl_spreadspoke_weather.csv"), index=False)
print("extras written:", sorted(os.listdir(EXTRA)))
