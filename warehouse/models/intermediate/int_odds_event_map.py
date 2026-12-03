"""Match each Odds API event to its ESPN game (results), using the engine's tested name matcher
(engine/common.py: match_game, both teams must match and start within 6 hours).
One row per odds event: event_id -> game_key, plus which odds outcome name is the ESPN home team."""
import os
import sys

import pandas as pd


def model(dbt, session):
    dbt.config(materialized="table")
    sys.path.insert(0, os.path.join(os.getcwd(), "engine"))
    from common import match_game

    ev = dbt.ref("stg_odds_lines").df()
    ev = ev.drop_duplicates("event_id")[["event_id", "sport", "home_team", "away_team", "commence_utc"]]
    res = dbt.ref("stg_results").df()
    cands = {}
    for r in res.itertuples(index=False):
        if pd.isna(r.start_utc):
            continue
        cands.setdefault(r.sport, []).append({"home": r.home_team, "away": r.away_team,
                                              "start": r.start_utc.to_pydatetime(), "league": r.league, "espn_id": r.espn_id})
    rows = []
    for e in ev.itertuples(index=False):
        g, swapped = match_game(e.home_team, e.away_team, e.commence_utc.to_pydatetime(), cands.get(e.sport, []))
        rows.append({
            "event_id": e.event_id, "sport": e.sport,
            "odds_home_team": e.home_team, "odds_away_team": e.away_team,
            "game_key": f"{g['league']}|{g['espn_id']}" if g else None,
            "espn_id": str(g["espn_id"]) if g else None,
            "espn_home_team": g["home"] if g else None, "espn_away_team": g["away"] if g else None,
            "home_outcome": (e.away_team if swapped else e.home_team) if g else e.home_team,
            "away_outcome": (e.home_team if swapped else e.away_team) if g else e.away_team,
            "swapped": bool(swapped), "matched": g is not None,
        })
    return pd.DataFrame(rows, columns=["event_id", "sport", "odds_home_team", "odds_away_team", "game_key", "espn_id",
                                       "espn_home_team", "espn_away_team", "home_outcome", "away_outcome", "swapped", "matched"])
