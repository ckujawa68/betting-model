"""Do hot streaks, passing (assists) and big covers predict the next cover? Pre-game information only."""
import sys, glob, warnings, math
warnings.filterwarnings("ignore")
ROOT = sys.argv[1]; BOX = sys.argv[2]
sys.path.insert(0, ROOT + "/engine")
import os; os.chdir(ROOT)
import numpy as np, pandas as pd
import hypolab as H
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

def zp(w, n, p=0.5):
    return (w - n * p) / math.sqrt(n * p * (1 - p)) if n else float("nan")

def load(sport, sub):
    h = H.load_history(sport)
    for c in ("hs", "as", "spr"):
        h[c] = pd.to_numeric(h[c], errors="coerce")
    h = h.dropna(subset=["hs", "as", "spr"])
    h["espn_id"] = pd.to_numeric(h.espn_id, errors="coerce")
    h["date"] = pd.to_datetime(h.date); h["base"] = h.season.astype(str).str.split("|").str[0]
    b = pd.concat([pd.read_parquet(f) for f in sorted(glob.glob(f"{BOX}/{sub}/team_box_*.parquet"))], ignore_index=True)
    b = b[b.season_type == 2] if "season_type" in b else b
    for c in ("assists", "field_goals_made", "field_goals_attempted", "three_point_field_goals_made",
              "three_point_field_goals_attempted", "turnovers", "team_score", "opponent_team_score", "offensive_rebounds"):
        b[c] = pd.to_numeric(b[c], errors="coerce")
    b["game_id"] = pd.to_numeric(b.game_id, errors="coerce")
    b = b.drop_duplicates(["game_id", "team_id"])
    b["ast_rate"] = b.assists / b.field_goals_made
    b["efg"] = (b.field_goals_made + 0.5 * b.three_point_field_goals_made) / b.field_goals_attempted
    b["fg3"] = b.three_point_field_goals_made / b.three_point_field_goals_attempted
    b["tov"] = b.turnovers
    b["ast"] = b.assists
    # attach the closing spread from our history: history has no ESPN ids, so match each game by date and both teams
    # (NBA by abbreviation, college by full name or school name), allowing a one-day date difference
    NBA = {"GS": "GSW", "NY": "NYK", "SA": "SAS", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS"}
    b["date"] = pd.to_datetime(b.game_date)
    hm = b[b.team_home_away == "home"]
    keys = {}
    for r in hm[["game_id", "date", "team_abbreviation", "opponent_team_abbreviation", "team_display_name",
                 "opponent_team_display_name", "team_location", "opponent_team_location"]].itertuples(index=False):
        if sport == "nba":
            names = [(NBA.get(r.team_abbreviation, r.team_abbreviation), NBA.get(r.opponent_team_abbreviation, r.opponent_team_abbreviation))]
        else:
            names = [(r.team_display_name, r.opponent_team_display_name), (r.team_location, r.opponent_team_location)]
        for hn, an in names:
            for dd in (0, -1, 1):
                keys.setdefault((r.date + pd.Timedelta(days=dd), hn, an), r.game_id)
    h["game_id"] = [keys.get((d, hn, an)) for d, hn, an in zip(h.date, h.home, h.away)]
    print(f"matched {h.game_id.notna().sum():,} of {len(h):,} history games to box scores")
    hh = h.dropna(subset=["game_id"]).drop_duplicates("game_id")[["game_id", "spr", "hs", "as", "base"]]
    hh["game_id"] = hh.game_id.astype("int64")
    b = b.merge(hh, on="game_id", how="inner")
    b = b[(b.team_score + b.opponent_team_score) == (b.hs + b["as"])]   # same final score in both sources
    home = b.team_home_away == "home"
    b["line"] = np.where(home, b.spr, -b.spr)
    b["cover_m"] = b.team_score - b.opponent_team_score + b.line
    b = b.sort_values(["team_id", "date", "game_id"])
    g = b.groupby(["team_id", "base"], sort=False)
    for c in ("ast_rate", "efg", "fg3", "tov", "ast", "cover_m"):
        lag = g[c].shift(1)
        k = [b.team_id, b.base]
        b[f"{c}_l5"] = lag.groupby(k).transform(lambda s: s.rolling(5, min_periods=4).mean())
        b[f"{c}_szn"] = lag.groupby(k).transform(lambda s: s.expanding(min_periods=8).mean())
        b[f"{c}_hot"] = b[f"{c}_l5"] - b[f"{c}_szn"]        # hot (+) or cold (-) vs the team's own season
    b["ats_streak"] = g.cover_m.shift(1).groupby([b.team_id, b.base]).transform(lambda s: (s > 0).rolling(3, min_periods=3).sum())
    b["big_cover_last"] = g.cover_m.shift(1) >= 10
    b["big_miss_last"] = g.cover_m.shift(1) <= -10
    # opponent's view of the same features
    feats = [f"{c}_{t}" for c in ("ast_rate", "efg", "fg3", "tov", "ast", "cover_m") for t in ("l5", "szn", "hot")] + ["ats_streak"]
    o = b[["game_id", "team_id"] + feats].rename(columns={"team_id": "opponent_team_id", **{f: "opp_" + f for f in feats}})
    b["opponent_team_id"] = b.opponent_team_id.astype(b.team_id.dtype)
    b = b.merge(o, on=["game_id", "opponent_team_id"], how="left")
    b = b[b.cover_m != 0].copy()
    b["covered"] = (b.cover_m > 0).astype(float)
    print(f"\n===== {sport.upper()}: {b.game_id.nunique():,} games with box score + closing spread, seasons {b.base.min()}..{b.base.max()}")
    return b, feats

def deciles(b, col, label):
    d = b.dropna(subset=[col])
    d = d[d.team_home_away == "home"] if False else d
    q = pd.qcut(d[col].rank(method="first"), 10, labels=False)
    t = d.groupby(q).covered.agg(["mean", "count"])
    seasons = sorted(d.base.unique()); half = seasons[len(seasons) // 2]
    top, bot = d[q == 9], d[q == 0]
    e, l = top[top.base < half], top[top.base >= half]
    print(f"{label:52s} coldest 10%: {t['mean'].iloc[0]:.3f}   hottest 10%: {t['mean'].iloc[-1]:.3f} "
          f"(n={int(t['count'].iloc[-1]):,}, z={zp(top.covered.sum(), len(top)):+.1f}; early seasons {e.covered.mean():.3f}, later {l.covered.mean():.3f})")

def big_cover_study(b, feats, sport):
    d = b.dropna(subset=["ast_rate_hot", "opp_ast_rate_hot", "efg_hot", "cover_m_l5"])
    big = d[d.cover_m.abs() >= 10]
    print(f"\n-- {sport}: games decided by 10+ points against the spread: {len(big)//2:,} of {len(d)//2:,} ({len(big)/len(d):.0%})")
    cols = ["ast_rate_hot", "efg_hot", "fg3_hot", "tov_hot", "cover_m_l5", "ats_streak", "opp_ast_rate_hot", "opp_efg_hot"]
    m = big.groupby(big.cover_m > 0)[cols].mean().T
    m.columns = ["teams that MISSED big", "teams that COVERED big"]
    print("Pre-game averages (what was known before tip):"); print(m.round(4).to_string())
    # train only on big-margin games of earlier seasons, test on later seasons (all games, and big games only)
    seasons = sorted(d.base.unique()); cut = seasons[len(seasons) // 2]
    X = cols; tr = big[big.base < cut]
    sc = StandardScaler().fit(tr[X].fillna(0))
    lr = LogisticRegression(C=0.1).fit(sc.transform(tr[X].fillna(0)), tr.covered)
    for name, te in (("later seasons, ALL games", d[d.base >= cut]), ("later seasons, big-margin games only", big[big.base >= cut])):
        p = lr.predict_proba(sc.transform(te[X].fillna(0)))[:, 1]
        conf = np.abs(p - 0.5); sel = conf >= np.quantile(conf, 0.8)
        won = np.where(p > 0.5, te.covered, 1 - te.covered)[sel]
        print(f"Model trained on big covers, bet its 20% most confident on {name}: {won.mean():.3f} cover (n={sel.sum():,}; need .524 at -110)")
    print("(the second line is not bettable: you cannot know in advance which games will be decided by 10+)")

for sport, sub in (("nba", "hoopR-nba-data/nba/team_box/parquet"), ("cbb", "hoopR-mbb-data/mbb/team_box/parquet")):
    b, feats = load(sport, sub)
    print("Cover rate by decile of the pre-game feature (each team-game; 0.500 = no effect; need 0.524 to profit at -110):")
    for col, label in (("ast_rate_hot", "Team passing HOT (assists per basket, last 5 vs season)"),
                       ("ast_hot", "Team assists HOT (raw assists, last 5 vs season)"),
                       ("efg_hot", "Team shooting HOT (eFG%, last 5 vs season)"),
                       ("fg3_hot", "Team 3-point shooting HOT (last 5 vs season)"),
                       ("cover_m_l5", "Team covering big lately (avg cover margin, last 5)"),
                       ("opp_efg_hot", "OPPONENT shooting hot"),
                       ("ats_streak", "Covered 3 straight (3 = hottest)")):
        if col == "ats_streak":
            t = b.dropna(subset=[col]).groupby(col).covered.agg(["mean", "count"]).round(3)
            print(f"{label:52s} " + "  ".join(f"{int(k)} of 3: {r['mean']:.3f} (n={int(r['count']):,})" for k, r in t.iterrows()))
        else:
            deciles(b, col, label)
    big_cover_study(b, feats, sport)
