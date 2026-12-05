# History extras (moved to the private data repo)

The Kaggle files that used to sit here (NHL 2025-26 opening and closing lines, NBA MGM bet and money shares,
NFL Spreadspoke weather) and the football-data.co.uk soccer history (`data/history/soccer.json`) now live in the
private repo `ckujawa68/betting-model-data` under `history/`:

- `history/extras/nhl_open_close_2025_26.csv`, `history/extras/nba_mgm_splits.csv`, `history/extras/nfl_spreadspoke_weather.csv`
- `history/soccer_football_data.json` (football-data.co.uk: "intended for private individuals only")
- `history/soccer_odds.json` (Kaggle archangel0x01 football odds movements 2018-26: opening and closing prices)

Their licenses are unstated or private-use-only, so they must not be republished here or on the website. The
nightly workflow checks the private repo out as `private/` (gitignored) when the DATA_REPO_TOKEN secret exists;
`engine/hypolab.py` reads them from there. The Pattern Lab can load the soccer files from your own computer with
"Load a file…" (they never leave the browser).
