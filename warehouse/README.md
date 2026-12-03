# Warehouse (DuckDB + dbt)

The repo's raw files, turned into tested tables. Nothing here is committed except code: the
database is rebuilt from `odds/`, `data/` and `data/history/` on every run, in a couple of seconds.

```
pip install -r warehouse/requirements.txt
dbt build --project-dir warehouse --profiles-dir warehouse            # build every table, run every test
dbt source freshness --project-dir warehouse --profiles-dir warehouse # fail if a feed is stale
```

Run both from the repo root. The result is `warehouse/betting.duckdb`; query it with
`duckdb warehouse/betting.duckdb` or `python -c "import duckdb; print(duckdb.connect('warehouse/betting.duckdb').sql('select ...'))"`.

## Tables

| Layer | Table | Grain | From |
|---|---|---|---|
| staging | `stg_odds_lines` | snapshot x event x book x market x outcome | `odds/lines/*.csv` |
| staging | `stg_results` | league x ESPN game | `data/results/*.csv` |
| staging | `stg_picks` | real, practice and scout pick | `data/picks/*_picks.json` (read as raw JSON, so a field changing type can't break the load) |
| staging | `stg_model_picks` | model-only pick | `data/model_picks/YYYY-MM.json` |
| staging | `stg_model_board` | board day x game | `data/model_board/*.json` |
| staging | `stg_espn_lines` | game x distinct line | `odds/espn/*.csv` (hourly ESPN check), first seen and last confirmed |
| staging | `stg_game_lines` | game | `data/game_lines/*.csv`: open and close chosen across ESPN and the paid snapshots |
| staging | `stg_history_games` | historical game | `data/history/<sport>.json`, unpacked from column lists |
| intermediate | `int_odds_event_map` | odds event | Python model: matches each Odds API event to its ESPN game with the engine's tested `match_game` |
| intermediate | `int_live_lines` | ESPN game | opening and closing numbers from our snapshots (DraftKings, then FanDuel) |
| mart | `fct_games` | game | history (2006 on) plus live ESPN finals; scores, open/close spread and total, moneylines, who covered |
| mart | `fct_picks` | pick | every track (`real`, `practice`, `scout`, `model`) in one shape; units recomputed from result and odds |
| mart | `fct_odds_snapshots` | saved price | with ESPN game key, side, no-vig probability, overround, opening/closing flags |
| mart | `dim_teams` | source x sport x team name | ESPN, history and Odds API names; odds names linked to ESPN names through matched games |

## Tests

`dbt build` fails on any of these:
- keys: `game_key`, `pick_id`, `snapshot_line_id`, `team_key` unique and not null; one row per snapshot, event, book, market and outcome
- accepted values: sport, track, model, bet type, result, loss reason, market, book, side
- odds math: prices never between -100 and +100; no-vig probabilities add to 1 in every market
- the CLV sign rule: a spread pick's CLV is its line minus the closing line, from our side
- the pick rules: at most one #1 pick and three top-3 picks a day (from Dec 1, 2026)
- links: a pick's `game_key` must point at a game of the same sport within a day, and a linked spread
  pick's cover margin and grade must fit the ESPN final
- sanity: closing spreads within 60 points, completed games have scores, estimated probabilities in (0, 1)

Warnings (shown, don't fail): 5 real picks a day since Dec 1, graded picks without a final score,
untagged real losses, markets with an odd overround, days present in both history and live data,
model picks whose game isn't in `fct_games` yet.

`dbt source freshness` fails when the newest odds snapshot is over 26 hours old (warns at 14), the
newest final score is over 72 hours old (warns at 36), or the hourly ESPN check hasn't confirmed a
line in 12 hours (warns at 3). The nightly run does both and fails loudly;
the Tests workflow runs `dbt build` on every push.

## Known gaps
- Real and practice picks get their `game_key` from `engine/picks_sync.py` once the final score is saved,
  so the newest day's picks are unlinked until the next nightly run. Soccer, NFL and college football
  picks link only when the results feed covers them.
- Live closing lines: `fct_games.close_source` says where each came from; the hourly ESPN check covers
  every league ESPN posts odds for, the paid snapshots college basketball, NBA and NHL.
- Results land a day after the odds, so today's odds events show `game_key` null until tomorrow's run.
