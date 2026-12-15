"""Hypothesis lab: test betting angles on history, a locked vault season and live games, and propose new ones.

Runs nightly (and by hand). Nothing here places or changes a real pick: it keeps a backlog of hypotheses,
scores each one in four windows, and publishes a scoreboard the morning picks run reads.

Windows, per sport:
  discovery  every history season except the last one, split into an early and a late half
  vault      the most recent history season, never searched by the generator, only used to confirm
  forward    live games (data/results + data/game_lines) played after the hypothesis was added
Stages: rejected (fails discovery or vault), forward-testing, ready (passed forward: the picks run may
promote it), retired (failed forward), promoted / demote (set from the backlog's status and live record),
needs-data (uses something the lab cannot compute yet), waiting (model-gap ideas still collecting games).

Market-timing and weak-market angles (added 2026-12-05):
  steam_for / steam_against   the line moved 1+ point (or 3+ points of win probability) toward / away from
                              the team between the opener and the close; bet at the close
  pub_low / pub_high / sharp_money   NBA share of bets on the team's spread (MGM history; no live feed yet)
  low_major / high_major      college basketball games between two weaker / two stronger teams, by a market
                              rating from the previous season's closing spreads (live: our ratings model)
  weekday / weekend           Monday-Thursday vs Friday-Sunday
  Every angle that does not peek at the close is also scored as if bet at the OPENING line, with its
  closing-line value (CLV). An angle whose openers beat the close (forward CLV t >= 2.5 over 100+ picks, and not
  losing at the opener) becomes "ready" with betAt "open": an early-line edge even if it loses at the close.
  An angle whose data does not exist in history (steam outside the NHL vault season) is tested forward only,
  with a higher bar (200+ forward picks, z >= 1.5).

Generators (each night):
  scan       every single angle and pair of angles in the predicate list below, per sport and market,
             with a false-discovery correction across everything tried; at most 3 new a night, 10 a week
  model-gap  where our ratings models (data/model_board) beat the market by edge size, side and venue,
             once there are enough graded games
  story      added by the morning picks run with engine/hypo_add.py (2-3 a day, each with a reason)

Usage: python engine/hypolab.py [--no-scan]
Writes data/hypotheses/backlog.json (source of truth), data/site/hypotheses.json (scoreboard) and
data/site/hypotheses_today.json (today's and upcoming games that match a live hypothesis).
"""
import csv
import datetime as dt
import glob
import math
import os
import sys
from itertools import combinations

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, read_json, write_json, today_ct, now_utc  # noqa: E402

BACKLOG = path("data", "hypotheses", "backlog.json")
BOARD = path("data", "site", "hypotheses.json")
TODAY = path("data", "site", "hypotheses_today.json")

from results import SPORT_OF  # noqa: E402

# the extra leagues (added 2026-12-05) have no history yet: every angle there is forward-only
SPORTS = ["nba", "nfl", "cbb", "cfb", "nhl", "soccer", "wcbb", "wnba", "chky", "mlb", "cbase", "ufl"]
LIVE_SPORT = {lg: sp for lg, sp in SPORT_OF.items() if sp in SPORTS}
CAL_SOCCER = {"mls", "nwsl", "nor1", "swe1", "bra1", "arg1", "jpn1", "libertadores"}  # spring-to-autumn seasons
P = {  # per sport: blowout margin, margin sd, min games for season-to-date angles, early/late season cut
    "nba": dict(blow=15, sd=12.5, k=10, early=10, late=60),
    "cbb": dict(blow=15, sd=11.0, k=8, early=5, late=25),
    "nfl": dict(blow=14, sd=13.5, k=4, early=3, late=12),
    "cfb": dict(blow=17, sd=16.0, k=4, early=3, late=9),
    "nhl": dict(blow=3, sd=2.4, k=10, early=10, late=65),
    "soccer": dict(blow=2, sd=1.7, k=6, early=5, late=28),
    "wcbb": dict(blow=15, sd=11.5, k=8, early=5, late=25),
    "wnba": dict(blow=15, sd=11.5, k=6, early=5, late=30),
    "chky": dict(blow=3, sd=2.4, k=6, early=5, late=25),
    "mlb": dict(blow=5, sd=4.4, k=15, early=15, late=130),
    "cbase": dict(blow=6, sd=5.0, k=10, early=10, late=40),
    "ufl": dict(blow=14, sd=13.5, k=3, early=2, late=8),
}
MARKETS = {"nba": ["spread", "total"], "nfl": ["spread", "teaser6", "total"], "cbb": ["spread", "total"],
           "cfb": ["spread", "total"], "nhl": ["ml", "total"], "soccer": ["ml", "total"],
           "wcbb": ["spread", "total"], "wnba": ["spread", "total"], "chky": ["ml", "total"], "mlb": ["ml", "total"],
           "cbase": ["ml", "total"], "ufl": ["spread", "total"]}
TEASER_P0 = math.sqrt(120 / 220)  # break-even per leg of a 2-team 6-point teaser at -120 (0.739)
GATES = dict(min_disc=300, min_disc_teaser=200, q=0.10, story_p=0.10, min_vault=40, min_forward=100, retire_forward=150)
# scan finds use the false-discovery q (thousands of tries); a story or seed is one pre-registered test, so it
# needs p <= story_p on discovery; both then need both halves and the vault (when it has enough games) to agree.
MAX_NEW_NIGHT, MAX_NEW_WEEK = 3, 10
GATES.update(forward_only_n=200, forward_only_z=1.5, open_n=100, open_clv_t=2.5)
# angles that use the closing line or final betting splits: never scored as if bet at the opener
LOOKAHEAD = {"steam_for", "steam_against", "tot_steam_up", "tot_steam_down", "pub_low", "pub_high", "sharp_money"}
EXTRA_COLS = ["ospr", "otot", "omlh", "omla", "ohp", "chp", "close_min", "pub_h", "pub_a", "mon_h", "mon_a"]


# ---------------------------------------------------------------- odds helpers
def implied(odds):
    try:
        o = float(odds)
    except (TypeError, ValueError):
        return np.nan
    if not np.isfinite(o) or abs(o) < 100:
        return np.nan
    return -o / (-o + 100) if o < 0 else 100 / (o + 100)


def novig_home(mlh, mla):
    h, a = implied(mlh), implied(mla)
    return h / (h + a) if h == h and a == a and h + a > 0 else np.nan


def phi(x):
    return 0.5 * (1 + np.vectorize(math.erf)(np.asarray(x, dtype=float) / math.sqrt(2)))


# ---------------------------------------------------------------- loading games
PRIVATE_HISTORY = {"soccer": ("private", "history", "soccer_odds.json")}  # licensed data, private repo only


BACKFILL = {"cbb": ("data", "history", "backfill", "cbb.json")}  # recent seasons from ESPN's odds feed (engine/backfill_cbb_odds.py)


def load_history(sport):
    priv = path(*PRIVATE_HISTORY[sport]) if sport in PRIVATE_HISTORY else None
    d = read_json(priv) if priv and os.path.exists(priv) else read_json(path("data", "history", f"{sport}.json"))
    if not d:
        return pd.DataFrame()
    g = history_frame(d, sport)
    bf = read_json(path(*BACKFILL[sport])) if sport in BACKFILL else None
    if bf and bf.get("n"):
        b = history_frame(bf, sport)
        # a season in both files comes from whichever has more games with a closing spread: the backfill also has
        # opening lines and moneylines, the main history (Covers) is complete for older seasons
        nb, ng = b[b.spr.notna()].season.value_counts(), g[g.spr.notna()].season.value_counts()
        use_b = {se for se in nb.index if nb[se] >= ng.get(se, 0)}
        g = pd.concat([g[~g.season.isin(use_b)], b[b.season.isin(use_b)]], ignore_index=True)
        g = g.sort_values("date", kind="stable").reset_index(drop=True)
    return g


def history_frame(d, sport):
    g = pd.DataFrame(d["cols"])
    g["date"] = pd.Timestamp(d["t0"]) + pd.to_timedelta(g["day"], unit="D")
    g["season"] = [d["seasons"][i] for i in g["se"]]
    g["home"] = [d["teams"][i] for i in g["h"]]
    g["away"] = [d["teams"][i] for i in g["a"]]
    if sport == "soccer":
        g["lgname"] = [d["leagues"][i] for i in g["lg"]]
        g["season"] = g["season"] + "|" + g["lgname"]  # streaks and season-to-date numbers per league table
    g["source"], g["espn_id"], g["start"] = "history", None, None
    for c in EXTRA_COLS:
        g[c] = pd.to_numeric(pd.Series(d["cols"][c]), errors="coerce") if c in d["cols"] else np.nan
    g = g[["date", "season", "home", "away", "hs", "as", "neu", "po", "spr", "sph", "spa", "tot", "op", "up",
           "mlh", "mla", "mld", "source", "espn_id", "start"] + EXTRA_COLS].copy()
    if sport == "nhl":
        attach_extra(g, path("data", "history", "extras", "nhl_open_close_2025_26.csv"),
                     {"open_home_win_prob": "ohp", "close_home_win_prob": "chp", "open_total": "otot"}, "date")
        g.loc[g.ohp.notna(), "close_min"] = 0  # consensus close at puck drop
    if sport == "nba":
        attach_extra(g, path("data", "history", "extras", "nba_mgm_splits.csv"),
                     {"spread_home_wager_percentage": "pub_h", "spread_away_wager_percentage": "pub_a",
                      "spread_home_stake_percentage": "mon_h", "spread_away_stake_percentage": "mon_a"}, "game_date")
    return g


def attach_extra(g, f, cols, datecol):
    """Join a Kaggle extras file to history games by date (within a day) and home/away codes. The files live in the
    private data repo (private/history/extras/, licenses not stated); the public path is the old location."""
    priv = path("private", "history", "extras", os.path.basename(f))
    f = priv if os.path.exists(priv) else f
    if not os.path.exists(f):
        return
    x = pd.read_csv(f)
    x["d"] = pd.to_datetime(x[datecol].astype(str).str[:10], errors="coerce")
    idx = {(r.home, r.away, d): i for i, (r, d) in enumerate(zip(g[["home", "away"]].itertuples(), g.date))}
    for _, r in x.iterrows():
        for off in (0, -1, 1):
            i = idx.get((r["home"], r["away"], r["d"] + pd.Timedelta(days=off)))
            if i is not None:
                for src, dst in cols.items():
                    g.iat[i, g.columns.get_loc(dst)] = pd.to_numeric(r[src], errors="coerce")
                break


def live_season(sport, t):
    if sport in ("nfl", "cfb", "ufl"):
        return str((t - pd.DateOffset(months=3)).year)
    if sport in ("wnba", "mlb", "cbase"):
        return str(t.year)
    y = (t - pd.DateOffset(months=6)).year
    return f"{y}-{str(y + 1)[-2:]}"


def load_live():
    """Live games: ESPN finals (data/results) joined to each game's closing line (data/game_lines), plus
    upcoming games that already have a line. Team names are ESPN's (they never meet history's names)."""
    lines = {}
    for f in sorted(glob.glob(path("data", "game_lines", "2*.csv"))):
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                lines[str(r["espn_id"])] = r
    res = {}
    for f in sorted(glob.glob(path("data", "results", "2*.csv"))):
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                res[(r["league"], str(r["espn_id"]))] = r
    rows = []
    keys = set(res) | {(r["league"], k) for k, r in lines.items()}
    for lg, eid in keys:
        sport = LIVE_SPORT.get(lg)
        if not sport:
            continue
        r, ln = res.get((lg, eid)), lines.get(eid, {})
        start = (r or ln).get("start_utc")
        if not start:
            continue
        t = pd.Timestamp(start).tz_convert("America/Chicago").tz_localize(None)
        done = bool(r) and str(r.get("completed")) == "True"

        def num(x):
            try:
                v = float(x)
                return v if np.isfinite(v) else np.nan
            except (TypeError, ValueError):
                return np.nan
        rows.append(dict(
            sport=sport, date=t.normalize(), start=start, espn_id=eid, source="live",
            season=(str(t.year) if lg in CAL_SOCCER else live_season(sport, t)) + (f"|{lg}" if sport == "soccer" else ""),
            home=(r or ln).get("home"), away=(r or ln).get("away"),
            hs=num(r.get("home_score")) if done else np.nan, **{"as": num(r.get("away_score")) if done else np.nan},
            neu=1 if r and str(r.get("neutral")) == "True" else 0, po=1 if r and str(r.get("season_type")) == "3" else 0,
            spr=num(ln.get("close_home_spread")), sph=num(ln.get("close_home_spread_price")), spa=num(ln.get("close_away_spread_price")),
            tot=num(ln.get("close_total")), op=num(ln.get("close_over_price")), up=num(ln.get("close_under_price")),
            mlh=num(ln.get("close_home_ml")), mla=num(ln.get("close_away_ml")), mld=num(ln.get("close_draw_ml")),
            ospr=num(ln.get("open_home_spread")), otot=num(ln.get("open_total")),
            omlh=num(ln.get("open_home_ml")), omla=num(ln.get("open_away_ml")), close_min=num(ln.get("minutes_before_start")),
            ohp=np.nan, chp=np.nan, pub_h=np.nan, pub_a=np.nan, mon_h=np.nan, mon_a=np.nan,
            completed=done))
    df = pd.DataFrame(rows)
    return {s: df[df.sport == s].drop(columns=["sport"]).reset_index(drop=True) for s in SPORTS} if len(df) else {}


# ---------------------------------------------------------------- college basketball tiers
def market_ratings(g):
    """Team ratings per season from closing spreads (least squares: home spread = away - home - hca)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import lsqr
    out = {}
    for season, x in g[g.spr.notna()].groupby("season"):
        teams = sorted(set(x.home) | set(x.away))
        ix = {t: i for i, t in enumerate(teams)}
        n, k = len(x), len(teams)
        rows = np.repeat(np.arange(n), 3)
        cols = np.column_stack([x.home.map(ix), x.away.map(ix), np.full(n, k)]).ravel()
        vals = np.column_stack([np.full(n, -1.0), np.full(n, 1.0), -(1 - x.neu.fillna(0).to_numpy())]).ravel()
        A = coo_matrix((vals, (rows, cols)), shape=(n, k + 1)).tocsr()
        r = lsqr(A, x.spr.to_numpy(), damp=0.01)[0][:k]
        out[season] = pd.Series(r, index=teams).rank(pct=True)
    return out


def live_cbb_tiers():
    d = read_json(path("sports", "cbb", "ratings_latest.json"), {}) or {}
    rs = d.get("ratings") or []
    if not rs:
        return {}
    pct = pd.Series({r["team"]: r.get("net", 0) for r in rs}).rank(pct=True)
    return pct.to_dict()


def tier_for_live_name(name, tiers, cache={}):
    """ESPN display names ("Iowa State Cyclones") to rating names ("Iowa State"): longest whole-word prefix."""
    if name in cache:
        return cache[name]
    best = None
    for t in tiers:
        if (name == t or str(name).startswith(t + " ")) and (best is None or len(t) > len(best)):
            best = t
    cache[name] = tiers.get(best, np.nan) if best else np.nan
    return cache[name]


def add_tiers(L, g, sport):
    L["tier"] = np.nan
    if sport != "cbb":
        return
    hist = g[g.source == "history"]
    ratings = market_ratings(hist)
    seasons = sorted(ratings)
    prev = {s: ratings[seasons[i - 1]] for i, s in enumerate(seasons) if i > 0}  # last season's rating: no peeking
    hmask = L.source == "history"
    L.loc[hmask, "tier"] = [prev.get(s, pd.Series(dtype=float)).get(t, np.nan) for s, t in zip(L.season[hmask], L.team[hmask])]
    tiers = live_cbb_tiers()
    if tiers:
        lmask = L.source == "live"
        L.loc[lmask, "tier"] = [tier_for_live_name(t, tiers) for t in L.team[lmask]]


# ---------------------------------------------------------------- features
def streak_before(values, hit):
    """For each position, how many consecutive previous values equal `hit` (NaN values are skipped)."""
    out, run = [], 0
    for v in values:
        out.append(run)
        if v != v:  # NaN: not counted, streak continues
            continue
        run = run + 1 if v == hit else 0
    return out


def team_rows(g, sport):
    """One row per team per game, with the team's angles known before the game (no peeking)."""
    g = g.sort_values("date").reset_index(drop=True)
    g["gid"] = np.arange(len(g))
    for c in EXTRA_COLS:
        if c not in g:
            g[c] = np.nan
    # win probabilities from moneylines where the source gave prices instead of probabilities
    nv_c = [novig_home(a, b) for a, b in zip(g.mlh, g.mla)]
    nv_o = [novig_home(a, b) for a, b in zip(g.omlh, g.omla)]
    g["chp"] = g.chp.where(g.chp.notna() | g.ohp.isna(), np.nan)
    g["ohp"] = g.ohp.fillna(pd.Series(nv_o))
    g["chp"] = g.chp.fillna(pd.Series(nv_c).where(g.ohp.notna()))
    side = []
    for s, o, sgn in (("home", "away", 1), ("away", "home", -1)):
        t = pd.DataFrame({
            "gid": g.gid, "date": g.date, "season": g.season, "team": g[s], "opp": g[o], "is_home": int(s == "home"),
            "neu": g.neu, "po": g.po, "source": g.source, "espn_id": g.espn_id, "start": g.start,
            "margin": (g.hs - g["as"]) * sgn, "line": g.spr * sgn,
            "price": g.sph if s == "home" else g.spa, "ml": g.mlh if s == "home" else g.mla,
            "tot": g.tot, "op": g.op, "up": g.up, "pts": g.hs + g["as"],
            "oline": g.ospr * sgn, "oml": g.omlh if s == "home" else g.omla, "otot": g.otot, "close_min": g.close_min,
            "oprob": g.ohp if s == "home" else 1 - g.ohp, "cprob": g.chp if s == "home" else 1 - g.chp,
            "pub": g.pub_h if s == "home" else g.pub_a, "mon": g.mon_h if s == "home" else g.mon_a})
        side.append(t)
    L = pd.concat(side, ignore_index=True).sort_values(["season", "team", "date", "gid"]).reset_index(drop=True)
    L["cm"] = L.margin + L.line
    L["cov"] = np.sign(L.cm)
    L["win"] = np.where(L.margin.isna(), np.nan, (L.margin > 0).astype(float))
    L["over_by"] = L.pts - L.tot
    grp = L.groupby(["season", "team"], sort=False)
    L["gp"] = grp.cumcount()
    L["rest"] = (L.date - grp.date.shift(1)).dt.days.clip(upper=10)
    # games in the last 4 nights including this one
    L["g4"] = 1
    for lag in (1, 2):
        L["g4"] += ((L.date - grp.date.shift(lag)).dt.days <= 3).astype(int)
    for col in ("margin", "cm", "over_by"):
        L["prev_" + col] = grp[col].shift(1)
    L["prev_dog_win"] = ((grp.line.shift(1) > 0) & (grp.margin.shift(1) > 0)).astype(int)
    L["loss_streak"] = 0
    L["win_streak"] = 0
    L["ats_loss_streak"] = 0
    L["ats_win_streak"] = 0
    for _, idx in grp.groups.items():
        w = L.loc[idx, "win"].tolist()
        c = L.loc[idx, "cov"].tolist()
        L.loc[idx, "loss_streak"] = streak_before(w, 0.0)
        L.loc[idx, "win_streak"] = streak_before(w, 1.0)
        L.loc[idx, "ats_loss_streak"] = streak_before(c, -1.0)
        L.loc[idx, "ats_win_streak"] = streak_before(c, 1.0)
    L["stc_cm"] = grp.cm.transform(lambda s: s.shift(1).expanding().mean())
    L["stc_margin"] = grp.margin.transform(lambda s: s.shift(1).expanding().mean())
    L["stc_win"] = grp.win.transform(lambda s: s.shift(1).expanding().mean())
    L["luck"] = L.stc_win - phi(L.stc_margin / P[sport]["sd"])
    # last meeting with this opponent this season
    L["prev_meet"] = L.groupby(["season", "team", "opp"], sort=False).margin.shift(1)
    # opponent's angles for the same game
    opp = L[["gid", "team", "rest", "loss_streak", "win_streak", "stc_cm", "luck", "gp", "prev_over_by"]].rename(
        columns={c: "opp_" + c for c in ["team", "rest", "loss_streak", "win_streak", "stc_cm", "luck", "gp", "prev_over_by"]})
    L = L.merge(opp, left_on=["gid", "opp"], right_on=["gid", "opp_team"], how="left").drop(columns=["opp_team"])
    L["rest_diff"] = L.rest - L.opp_rest
    add_tiers(L, g, sport)
    L = L.merge(L[["gid", "team", "tier"]].rename(columns={"team": "opp", "tier": "opp_tier"}), on=["gid", "opp"], how="left")
    L["true_close"] = L.close_min.isna() | (L.close_min <= 60)
    return L


# ---------------------------------------------------------------- predicates
def thresholds(L, sport):
    k = P[sport]["k"]
    x = L[(L.source == "history") & (L.gp >= k)]
    q = lambda s, p: float(s.quantile(p)) if s.notna().any() else np.nan  # noqa: E731
    return {"hot": q(x.stc_cm, 0.9), "cold": q(x.stc_cm, 0.1),
            "tot_high": q(L.drop_duplicates("gid").tot, 0.8), "tot_low": q(L.drop_duplicates("gid").tot, 0.2)}


def team_predicates(L, sport, th):
    p, a = P[sport], lambda s: s.fillna(False).astype(bool)  # noqa: E731
    k = p["k"]
    al = L.line.abs()
    return {
        "fav": a(L.line < 0), "dog": a(L.line > 0), "home": a((L.is_home == 1) & (L.neu == 0)),
        "away": a((L.is_home == 0) & (L.neu == 0)), "neutral": a(L.neu == 1),
        "line_0_3": a(al <= 3), "line_3_7": a((al > 3) & (al <= 7)), "line_7_12": a((al > 7) & (al <= 12)), "line_12p": a(al > 12),
        "wong_fav": a((L.line >= -8.5) & (L.line <= -7.5)), "wong_dog": a((L.line >= 1.5) & (L.line <= 2.5)),
        "b2b": a(L.rest <= 1), "rested": a(L.rest >= 3), "rest_adv2": a(L.rest_diff >= 2), "rest_dis2": a(L.rest_diff <= -2),
        "three_in_four": a(L.g4 >= 3), "opp_b2b": a(L.opp_rest <= 1),
        "loss3": a(L.loss_streak >= 3), "loss5": a(L.loss_streak >= 5), "win4": a(L.win_streak >= 4),
        "ats_loss3": a(L.ats_loss_streak >= 3), "ats_win3": a(L.ats_win_streak >= 3),
        "opp_loss3": a(L.opp_loss_streak >= 3), "opp_win4": a(L.opp_win_streak >= 4),
        "blowout_loss_prev": a(L.prev_margin <= -p["blow"]), "blowout_win_prev": a(L.prev_margin >= p["blow"]),
        "upset_win_prev": a(L.prev_dog_win == 1),
        "hot_ats": a((L.gp >= k) & (L.stc_cm >= th["hot"])), "cold_ats": a((L.gp >= k) & (L.stc_cm <= th["cold"])),
        "opp_hot_ats": a((L.opp_gp >= k) & (L.opp_stc_cm >= th["hot"])), "opp_cold_ats": a((L.opp_gp >= k) & (L.opp_stc_cm <= th["cold"])),
        "lucky": a((L.gp >= k) & (L.luck >= 0.10)), "unlucky": a((L.gp >= k) & (L.luck <= -0.10)),
        "opp_lucky": a((L.opp_gp >= k) & (L.opp_luck >= 0.10)), "opp_unlucky": a((L.opp_gp >= k) & (L.opp_luck <= -0.10)),
        "early": a(L.gp < p["early"]), "late": a(L.gp >= p["late"]), "playoff": a(L.po == 1),
        "revenge": a(L.prev_meet <= -10 if sport not in ("nhl", "soccer") else L.prev_meet <= -2),
        "ml_big_fav": a(L.ml <= -250), "ml_dog_150": a(L.ml >= 150),
        "steam_for": a(((L.line - L.oline) <= -1) | ((L.cprob - L.oprob) >= 0.03)),
        "steam_against": a(((L.line - L.oline) >= 1) | ((L.cprob - L.oprob) <= -0.03)),
        "pub_low": a(L.pub <= 35), "pub_high": a(L.pub >= 65), "sharp_money": a((L.mon - L.pub) >= 15),
        "low_major": a((L.tier < 0.5) & (L.opp_tier < 0.5)), "high_major": a((L.tier >= 0.75) & (L.opp_tier >= 0.75)),
        "weekday": a(L.date.dt.dayofweek <= 3), "weekend": a(L.date.dt.dayofweek >= 4),
    }


def total_predicates(G, sport, th):
    a = lambda s: s.fillna(False).astype(bool)  # noqa: E731
    p = P[sport]
    return {
        "tot_high": a(G.tot >= th["tot_high"]), "tot_low": a(G.tot <= th["tot_low"]),
        "either_b2b": a((G.rest <= 1) | (G.opp_rest <= 1)), "both_b2b": a((G.rest <= 1) & (G.opp_rest <= 1)),
        "both_prev_over": a((G.prev_over_by > 0) & (G.opp_prev_over_by > 0)),
        "both_prev_under": a((G.prev_over_by < 0) & (G.opp_prev_over_by < 0)),
        "playoff": a(G.po == 1), "early": a(G.gp < p["early"]), "late": a(G.gp >= p["late"]), "neutral": a(G.neu == 1),
        "tot_steam_up": a((G.tot - G.otot) >= (0.5 if sport in ("nhl", "soccer") else 1.0)),
        "tot_steam_down": a((G.tot - G.otot) <= -(0.5 if sport in ("nhl", "soccer") else 1.0)),
        "low_major": a((G.tier < 0.5) & (G.opp_tier < 0.5)), "high_major": a((G.tier >= 0.75) & (G.opp_tier >= 0.75)),
        "weekday": a(G.date.dt.dayofweek <= 3), "weekend": a(G.date.dt.dayofweek >= 4),
    }


# ---------------------------------------------------------------- bets and scoring
def asian(diff, line):
    """Grade a bet that wins when diff > 0 (diff = goals over the line, or cover margin), with quarter lines
    (x.25 / x.75) split into two half-stakes at line -/+ 0.25. Returns (won, weight): won 1/0 (NaN for a full
    push) and weight 1 for a full result or 0.5 when half the stake pushed (half win / half loss)."""
    diff, line = np.asarray(diff, dtype=float), np.asarray(line, dtype=float)
    q = np.isclose(np.mod(np.abs(line), 0.5), 0.25)
    off = np.where(q, 0.25, 0.0)
    a, b = np.sign(diff + off), np.sign(diff - off)        # the two halves (equal when not a quarter line)
    s = a + b                                               # 2 win, 1 half win, 0 push, -1 half loss, -2 loss
    won = np.where(np.isnan(diff), np.nan, np.where(s > 0, 1.0, np.where(s < 0, 0.0, np.nan)))
    w = np.where(np.abs(s) == 1, 0.5, 1.0)
    return won, w



def bet_columns(L, G, market, bet):
    """won (1/0, NaN = push or no result), p0 (break-even probability) and the stake weight (0.5 when half of a
    quarter-line bet pushed) for each row."""
    if market == "spread":
        won, w = asian(L.cm, L.line)
        p0 = L.price.map(implied).fillna(implied(-110))
        return pd.Series(won, index=L.index), p0, pd.Series(w, index=L.index)
    one = pd.Series(1.0, index=L.index)
    if market == "teaser6":
        c = L.cm + 6
        won = np.where(c.isna() | (c == 0), np.nan, (c > 0).astype(float))
        return pd.Series(won, index=L.index), pd.Series(TEASER_P0, index=L.index), one
    if market == "ml":
        won = np.where(L.margin.isna() | L.ml.isna(), np.nan, (L.margin > 0).astype(float))
        return pd.Series(won, index=L.index), L.ml.map(implied), one
    # totals (game rows from the home side); quarter lines grade as two half-stakes (weights in G.attrs)
    ob = G.over_by
    won, w = asian(ob if bet == "over" else -ob, G.tot)
    p0 = (G.op if bet == "over" else G.up).map(implied).fillna(implied(-110))
    return pd.Series(won, index=G.index), p0, pd.Series(w, index=G.index)


def open_columns(F, market, bet):
    """won and p0 as if bet at the OPENING line, and the closing-line value of that bet (+ = beat the close).
    CLV: spreads and totals in points, moneylines in percentage points of win probability."""
    nan = pd.Series(np.nan, index=F.index)
    one = pd.Series(1.0, index=F.index)
    tc = F.true_close
    if market == "spread":
        won, w = asian(F.margin + F.oline, F.oline)
        return pd.Series(won, index=F.index), pd.Series(implied(-110), index=F.index), (F.oline - F.line).where(tc), pd.Series(w, index=F.index)
    if market == "teaser6":
        return nan, nan, nan, one
    if market == "ml":
        won = pd.Series(np.where(F.margin.isna() | F.oml.isna(), np.nan, (F.margin > 0).astype(float)), index=F.index)
        return won, F.oml.map(implied), ((F.cprob - F.oprob) * 100).where(tc), one
    ob = F.pts - F.otot
    won, w = asian(ob if bet == "over" else -ob, F.otot)
    clv = (F.tot - F.otot) if bet == "over" else (F.otot - F.tot)
    return pd.Series(won, index=F.index), pd.Series(implied(-110), index=F.index), clv.where(tc), pd.Series(w, index=F.index)


def clv_stats(x):
    x = x.dropna()
    n = len(x)
    if n == 0:
        return dict(n=0, mean=None, t=None)
    sd = float(x.std(ddof=1)) if n > 1 else 0.0
    return dict(n=int(n), mean=round(float(x.mean()), 3), t=round(float(x.mean() / (sd / math.sqrt(n))), 2) if sd > 0 else None)


def score(won, p0, wt=None):
    """n bets, wins, win rate, break-even, ROI per unit staked, z and one-sided p. wt: stake weight per bet (0.5 when
    half of a quarter-line bet pushed: that half returns its stake, the other half wins or loses)."""
    ok = won.notna() & p0.notna()
    w, p = won[ok].to_numpy(), p0[ok].to_numpy()
    k = np.ones(len(w)) if wt is None else wt[ok].to_numpy()
    n = len(w)
    if n == 0:
        return dict(n=0, wins=0, rate=None, breakeven=None, roi=None, z=None, p=None)
    profit = k * np.where(w == 1, (1 - p) / p, -1.0)
    var = float((k * k * p * (1 - p)).sum())
    z = float((k * (w - p)).sum() / math.sqrt(var)) if var > 0 else 0.0
    return dict(n=int(n), wins=int(w.sum()), rate=round(float((k * w).sum() / k.sum()), 4), breakeven=round(float(p.mean()), 4),
                roi=round(float(profit.mean()), 4), z=round(z, 3), p=float(0.5 * math.erfc(z / math.sqrt(2))))


def bh(pvals):
    """Benjamini-Hochberg q-values."""
    p = np.asarray(pvals, dtype=float)
    n = len(p)
    if n == 0:
        return []
    order = np.argsort(p)
    q = np.empty(n)
    prev = 1.0
    for rank, i in reversed(list(enumerate(order, start=1))):
        prev = min(prev, p[i] * n / rank)
        q[i] = prev
    return q.tolist()


# ---------------------------------------------------------------- per-sport frames
class SportData:
    def __init__(self, sport, hist, live):
        self.sport = sport
        if live is not None and len(live) and hist is not None and len(hist):
            live = live[live.date > hist.date.max()]  # history already has these games, with lines
        frames = [x for x in (hist, live) if x is not None and len(x)]
        g = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        self.ok = len(g) > 0
        if not self.ok:
            return
        for c in ("hs", "as", "neu", "po", "spr", "sph", "spa", "tot", "op", "up", "mlh", "mla", "mld"):
            g[c] = pd.to_numeric(g[c], errors="coerce")
        g["date"] = pd.to_datetime(g["date"])
        self.L = team_rows(g, sport)
        self.th = thresholds(self.L, sport)
        self.tp = team_predicates(self.L, sport, self.th)
        self.G = self.L[self.L.is_home == 1].copy()
        self.gp_ = total_predicates(self.G, sport, self.th)
        hs = sorted(self.L.loc[self.L.source == "history", "season"].unique(), key=lambda s: s.split("|")[0])
        base = sorted({s.split("|")[0] for s in hs})
        nv = 2 if sport in ("nfl", "cfb") else 1  # football seasons are short: lock the last two
        hb = self.L.loc[self.L.source == "history", "season"].str.split("|").str[0].value_counts()
        if len(base) > nv + 2 and hb.get(base[-1], 0) < 0.4 * hb.median():
            nv += 1                                # newest season only partly played (backfill to early December): lock one more
        self.vault_seasons = base[-nv:] if len(base) > nv else base[-1:]
        self.vault_season = ", ".join(self.vault_seasons)
        disc = [s for s in base if s not in self.vault_seasons]
        self.half = disc[len(disc) // 2] if disc else None
        for F in (self.L, self.G):
            b = F.season.str.split("|").str[0]
            F["win_disc"] = (F.source == "history") & ~b.isin(self.vault_seasons)
            F["win_early"] = F.win_disc & (b < self.half) if self.half else False
            F["win_late"] = F.win_disc & (b >= self.half) if self.half else False
            F["win_vault"] = (F.source == "history") & b.isin(self.vault_seasons)
            F["win_live"] = (F.source == "live")
            F["base_season"] = b

    def frame_for(self, market):
        return (self.G, self.gp_) if market == "total" else (self.L, self.tp)

    def mask(self, market, when):
        F, preds = self.frame_for(market)
        m = pd.Series(True, index=F.index)
        for w in when:
            if w not in preds:
                return None
            m &= preds[w]
        return m


def evaluate(sd, spec, since=None):
    market, bet = spec["market"], spec.get("bet", "team")
    m = sd.mask(market, spec["when"])
    if m is None:
        return None
    F, _ = sd.frame_for(market)
    won, p0, wt = bet_columns(F, F, market, bet)

    def S(x):
        return score(won[x], p0[x], wt[x])
    out = {k: S(m & F[col]) for k, col in (("discovery", "win_disc"), ("vault", "win_vault"))}
    # halves over the seasons where this angle has data (public splits, for example, start in 2021-22)
    seasons = sorted(F.base_season[m & F.win_disc].unique())
    if len(seasons) >= 2:
        mid = seasons[len(seasons) // 2]
        e, l = m & F.win_disc & (F.base_season < mid), m & F.win_disc & (F.base_season >= mid)
    else:
        e, l = m & F.win_early, m & F.win_late
    out["early"], out["late"] = S(e), S(l)
    fwd = m & F.win_live
    if since:
        fwd &= F.date > pd.Timestamp(since)
    out["forward"] = S(fwd)
    if not LOOKAHEAD.intersection(spec["when"]) and market != "teaser6":
        ow, op0, clv, owt = open_columns(F, market, bet)
        hist_open = m & F.win_disc | (m & F.win_vault)
        out["historyOpen"] = score(ow[hist_open], op0[hist_open], owt[hist_open])
        out["forwardOpen"] = score(ow[fwd], op0[fwd], owt[fwd])
        out["clv"] = clv_stats(clv[fwd])
    return out


# ---------------------------------------------------------------- stage logic
def history_pass(st, market, q, source="story"):
    d, e, l = st["discovery"], st["early"], st["late"]
    need = GATES["min_disc_teaser"] if market == "teaser6" else GATES["min_disc"]
    sig = (q is not None and q <= GATES["q"]) if source == "scan" else (d["p"] is not None and d["p"] <= GATES["story_p"])
    return d["n"] >= need and (d["z"] or 0) > 0 and sig and (e["roi"] or -1) > 0 and (l["roi"] or -1) > 0


def vault_pass(st):
    """Fails only on a losing vault with enough games; a thin vault leaves it to the forward test."""
    v = st["vault"]
    return v["n"] < GATES["min_vault"] or (v["roi"] or -1) > 0


def open_pass(st):
    """Early-line edge: bets at the opener beat the close and do not lose at the opener."""
    fo, c = st.get("forwardOpen"), st.get("clv")
    return bool(fo and c and c["n"] >= GATES["open_n"] and (c["t"] or 0) >= GATES["open_clv_t"]
                and fo["n"] >= GATES["open_n"] and fo["roi"] is not None and fo["roi"] >= 0)


def stage_for(h, st, q):
    if st is None:
        return "needs-data"
    h["betAt"] = "close"
    f = st["forward"]
    status = h.get("status", "")
    if status != "promoted" and open_pass(st):
        h["betAt"] = "open"
        return "ready"
    if h.get("source") == "model-gap":
        pass
    elif st["discovery"]["n"] == 0 and h["market"] != "teaser6":
        # the angle's data does not exist in the discovery seasons: forward test only, with a higher bar
        if not vault_pass(st):
            return "rejected"
        h["forwardOnly"] = True
        if status == "promoted":
            return "demote" if f["n"] >= GATES["retire_forward"] and (f["roi"] or 0) < 0 else "promoted"
        if f["n"] >= GATES["forward_only_n"] and (f["roi"] or -1) > 0 and (f["z"] or 0) >= GATES["forward_only_z"]:
            return "ready"
        if f["n"] >= GATES["forward_only_n"] + 100 and (f["roi"] or 0) < 0:
            return "retired"
        return "forward-testing"
    else:
        if not history_pass(st, h["market"], q, h.get("source")):
            return "rejected"
        if not vault_pass(st):
            return "rejected"
    if status == "promoted":
        return "demote" if f["n"] >= GATES["retire_forward"] and (f["roi"] or 0) < 0 else "promoted"
    if f["n"] >= GATES["retire_forward"] and (f["roi"] or 0) < 0:
        return "retired"
    if f["n"] >= GATES["min_forward"] and (f["roi"] or -1) > 0 and (f["z"] or -1) > 0:
        return "ready"
    return "forward-testing"


def spec_key(h):
    return (h["sport"], h["market"], h.get("bet", "team"), tuple(sorted(h["when"])))


# ---------------------------------------------------------------- generators
def scan(data, backlog, today):
    """Every single angle and pair, per sport and market; discovery only, then vault; FDR across all."""
    seen = {spec_key(h) for h in backlog}
    tested = []
    for sport, sd in data.items():
        if not sd.ok:
            continue
        for market in MARKETS[sport]:
            bets = ["over", "under"] if market == "total" else ["team"]
            _, preds = sd.frame_for(market)
            names = list(preds)
            if market == "teaser6":
                names = [n for n in names if n not in ("ml_big_fav", "ml_dog_150")]
            combos = [(n,) for n in names] + list(combinations(names, 2))
            F, _ = sd.frame_for(market)
            for bet in bets:
                won, p0, wt = bet_columns(F, F, market, bet)
                for c in combos:
                    m = preds[c[0]] if len(c) == 1 else (preds[c[0]] & preds[c[1]])
                    dm = m & F.win_disc
                    if int(dm.sum()) < (GATES["min_disc_teaser"] if market == "teaser6" else GATES["min_disc"]):
                        continue
                    d = score(won[dm], p0[dm], wt[dm])
                    em, lm, vm = m & F.win_early, m & F.win_late, m & F.win_vault
                    tested.append(dict(sport=sport, market=market, bet=bet, when=list(c), disc=d,
                                       early=score(won[em], p0[em], wt[em]), late=score(won[lm], p0[lm], wt[lm]),
                                       vault=score(won[vm], p0[vm], wt[vm])))
    q = bh([t["disc"]["p"] for t in tested])
    for t, qq in zip(tested, q):
        t["q"] = qq
    passed = [t for t in tested if (t["disc"]["z"] or 0) > 0 and t["q"] <= GATES["q"] and (t["early"]["roi"] or -1) > 0
              and (t["late"]["roi"] or -1) > 0 and vault_pass({"vault": t["vault"]})]
    passed.sort(key=lambda t: -(t["disc"]["z"] or 0))
    week_ago = (today - dt.timedelta(days=7)).isoformat()
    added_week = sum(1 for h in backlog if h.get("source") == "scan" and h.get("since", "") > week_ago)
    room = max(0, min(MAX_NEW_NIGHT, MAX_NEW_WEEK - added_week))
    new = []
    for t in passed:
        if len(new) >= room:
            break
        key = (t["sport"], t["market"], t["bet"], tuple(sorted(t["when"])))
        if key in seen:
            continue
        seen.add(key)
        new.append(dict(sport=t["sport"], market=t["market"], bet=t["bet"], when=t["when"], source="scan",
                        title=f"{t['sport'].upper()} {t['market']} {t['bet']}: " + " + ".join(t["when"]),
                        story="Found by the nightly scan; needs a reason before promotion.",
                        found={"discovery": t["disc"], "vault": t["vault"], "q": round(t["q"], 4)}))
    return new, dict(tried=len(tested), passed=len(passed))


def model_gap(today):
    """Where our ratings models beat the market, per model track: graded model-board games by edge band, side and
    venue. Spread tracks (college basketball, NBA, the extra basketball and football leagues) grade the cover at the
    posted spread; win-probability tracks (NHL and the extra hockey, baseball and soccer leagues) grade the side's
    win at its posted price. Each track also reports how far the true close moved toward the model (closeMove)."""
    tracks = {}
    for f in sorted(glob.glob(path("data", "model_board", "*.json"))) + sorted(glob.glob(path("data", "model_board", "*", "*.json"))):
        b = read_json(f, {}) or {}
        if not isinstance(b, dict):
            continue
        for g in b.get("games", []):
            if g.get("edge") is None or not g.get("espnId"):
                continue
            mkt = g.get("market") or ("spread" if g.get("postedHomeSpread") is not None else None)
            if mkt is None:
                continue
            track = f"{g['league']}-ratings-v0" if g.get("league") else b.get("model", "model")
            tracks.setdefault(track, {})[str(g["espnId"])] = dict(g, market=mkt)
    res = {}
    for f in glob.glob(path("data", "results", "2*.csv")):
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                if str(r.get("completed")) == "True":
                    res[str(r["espn_id"])] = r
    out, total = {}, 0
    for track, games in sorted(tracks.items()):
        rows = []
        for eid, g in games.items():
            r = res.get(eid)
            if not r:
                continue
            try:
                margin = float(r["home_score"]) - float(r["away_score"])
            except (TypeError, ValueError):
                continue
            edge = float(g["edge"])
            home_side = edge > 0
            if g["market"] == "spread":
                line = float(g["postedHomeSpread"])
                cm = (margin + line) if home_side else -(margin + line)
                won, p0, fav = (np.nan if cm == 0 else float(cm > 0)), implied(-110), (line < 0) == home_side
            else:
                odds = g.get("postedHomeMl") if home_side else g.get("postedAwayMl")
                won = float(margin > 0) if home_side else float(margin < 0)
                p0, fav = implied(odds), (g.get("noVigHomeProb") or 0.5) > 0.5 if home_side else (g.get("noVigHomeProb") or 0.5) < 0.5
            rows.append(dict(edge=abs(edge), home_side=home_side, fav=fav, won=won, p0=p0))
        df = pd.DataFrame(rows)
        total += len(df)
        st = {"graded": len(df), "needed": 200, "market": next(iter(games.values()))["market"]}
        if st["market"] == "spread":
            st["closeMove"] = model_close_move(list(games.values()))
        if len(df) >= 200:
            bands = (3, 5, 7) if st["market"] == "spread" else (3, 5, 8)
            st["all"] = score(df.won, df.p0)
            st["promising"] = []
            for lo in bands:
                for lab, m in (("all", df.edge >= lo), ("home", (df.edge >= lo) & df.home_side), ("away", (df.edge >= lo) & ~df.home_side),
                               ("fav", (df.edge >= lo) & df.fav), ("dog", (df.edge >= lo) & ~df.fav)):
                    x = df[m]
                    if len(x) >= 120:
                        sc = score(x.won, x.p0)
                        if (sc["z"] or 0) > 1.0:
                            st["promising"].append(dict(edge_min=lo, side=lab, stats=sc))
        out[track] = st
    return [], {"graded": total, "needed": 200, "tracks": out}


def model_close_move(games):
    """Timing test of the ratings models: from the line when the model ran to the true close, how often and how
    far did the market move toward the model's side? Positive = the model beats the close (CLV)."""
    closes = {}
    for f in glob.glob(path("data", "game_lines", "2*.csv")):
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                try:
                    if float(r.get("minutes_before_start") or 9999) <= 60 and r.get("close_home_spread"):
                        closes[str(r["espn_id"])] = float(r["close_home_spread"])
                except ValueError:
                    pass
    mv = []
    for g in {str(x["espnId"]): x for x in games}.values():
        c = closes.get(str(g["espnId"]))
        if c is None or abs(float(g["edge"])) < 1:
            continue
        posted = float(g["postedHomeSpread"])
        mv.append((posted - c) if float(g["edge"]) > 0 else (c - posted))
    s = clv_stats(pd.Series(mv, dtype=float))
    s["towardShare"] = round(float(np.mean([m > 0 for m in mv if m != 0])), 3) if any(m != 0 for m in mv) else None
    return s


# ---------------------------------------------------------------- matches for today and upcoming games
def today_matches(data, backlog, today):
    out = []
    for h in backlog:
        if h.get("stage") not in ("forward-testing", "ready", "promoted"):
            continue
        sd = data.get(h["sport"])
        if not sd or not sd.ok:
            continue
        m = sd.mask(h["market"], h["when"])
        if m is None:
            continue
        F, _ = sd.frame_for(h["market"])
        up = m & F.win_live & (F.date >= pd.Timestamp(today)) & F.margin.isna()
        for _, r in F[up].iterrows():
            out.append(dict(id=h["id"], stage=h["stage"], betAt=h.get("betAt", "close"), sport=h["sport"], market=h["market"], bet=h.get("bet", "team"),
                            date=str(r.date.date()), espnId=r.espn_id, start=r.start,
                            team=r.team if h["market"] != "total" else None, opponent=r.opp if h["market"] != "total" else None,
                            line=None if pd.isna(r.line) else float(r.line), total=None if pd.isna(r.tot) else float(r.tot)))
    return out


# ---------------------------------------------------------------- main
def next_id(backlog):
    nums = [int(h["id"][1:]) for h in backlog if str(h.get("id", "")).startswith("L") and h["id"][1:].isdigit()]
    return f"L{(max(nums) + 1) if nums else 1:03d}"


def run(do_scan=True):
    today = today_ct()
    backlog = read_json(BACKLOG, []) or []
    live = load_live()
    data = {s: SportData(s, load_history(s), live.get(s)) for s in SPORTS}

    new, scan_info = scan(data, backlog, today) if do_scan else ([], {"tried": 0, "passed": 0})
    for h in new:
        h["id"], h["since"], h["status"], h["createdBy"] = next_id(backlog), today.isoformat(), "", "hypolab-scan"
        backlog.append(h)
    gap_new, gap_info = model_gap(today)

    stats = []
    for h in backlog:
        sd = data.get(h["sport"])
        stats.append(evaluate(sd, h, h.get("since")) if sd and sd.ok else None)
    q = [h.get("found", {}).get("q") if h.get("source") == "scan" else None for h in backlog]
    for h, st, qq in zip(backlog, stats, q):
        h["stage"] = stage_for(h, st, qq)
        h["q"] = qq
        h["stats"] = st
        h["checked"] = today.isoformat()
    matches = today_matches(data, backlog, today)

    write_json(BACKLOG, backlog)
    counts = {}
    for h in backlog:
        counts[h["stage"]] = counts.get(h["stage"], 0) + 1
    brief = lambda h: {k: h.get(k) for k in ("id", "title", "sport", "market", "bet", "when", "source", "since", "stage", "q", "betAt")} | {  # noqa: E731
        k: (h.get("stats") or {}).get(k) for k in ("forward", "discovery", "vault", "forwardOpen", "clv", "historyOpen")}
    write_json(BOARD, {
        "builtAt": now_utc().isoformat(timespec="minutes"), "gates": GATES, "counts": counts,
        "scan": scan_info, "modelGap": gap_info, "vaultSeasons": {s: d.vault_season for s, d in data.items() if d.ok},
        "newToday": [brief(h) for h in backlog if h.get("since") == today.isoformat()],
        "ready": [brief(h) for h in backlog if h["stage"] == "ready"],
        "forward": sorted([brief(h) for h in backlog if h["stage"] in ("forward-testing", "promoted", "demote")],
                          key=lambda x: -((x["forward"] or {}).get("n") or 0)),
        "rejected": len([h for h in backlog if h["stage"] == "rejected"]),
        "openLeaders": sorted([brief(h) for h in backlog if ((h.get("stats") or {}).get("clv") or {}).get("n")],
                              key=lambda x: -((x["clv"] or {}).get("t") or -99))[:8],
    })
    write_json(TODAY, {"date": today.isoformat(), "matches": matches})
    print(f"hypolab: {len(backlog)} hypotheses {counts}; scan tried {scan_info['tried']}, passed {scan_info['passed']}, "
          f"added {len(new)}; model-gap graded {gap_info.get('graded')}; {len(matches)} upcoming matches")
    return backlog


if __name__ == "__main__":
    run(do_scan="--no-scan" not in sys.argv)
