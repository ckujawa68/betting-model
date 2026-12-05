# History extras

Data from Kaggle that the history format (one row per game: closing lines and scores) has no columns for.
Built by `scripts/merge_kaggle_history.py`, which also merged the parts that do fit into `data/history/nhl.json`
and `nba.json`. Nothing reads these files automatically yet; they are inputs for the open hypotheses in betmodel.

| File | What it holds | Source |
|---|---|---|
| `nhl_open_close_2025_26.csv` | Every 2025-26 NHL game (1,394, regular season and playoffs): consensus opening and closing win probability, puck line and total from a median of about 20 books, plus the closing cover and over probabilities. Opening vs closing, for the early-line hypothesis (H1). | Kaggle `minmaxer/nhl-closing-odds-2025-26` |
| `nba_mgm_splits.csv` | NBA 2021-22 to February 2026 (6,081 games): MGM's pregame spread, total and moneyline with prices, results, and the share of bets and of money on each side. One line per game, no opening line. For a fade-the-public test. | Kaggle `caseydurfee/mgm-grand-nba-betting-data` |
| `nfl_spreadspoke_weather.csv` | NFL 1966-2025 (14,371 games): results, favorite and spread, over/under (from 1979), stadium, neutral site, temperature, wind, humidity and weather notes. Weather is mostly filled through 2018 and patchy after. For a longer retest of the weather Unders that failed the 2006-on holdout. | Kaggle `tobycrabtree/nfl-scores-and-betting-data` (Spreadspoke) |

Notes
- The archangel0x01 NBA/NHL/college basketball set's NHL prices are 3-way regulation averages (home, draw, away),
  not moneylines; the merge turns them into approximate moneylines (home gets half of the draw, 2.4% margin added).
  Its per-book table is moneyline-only and has almost no NBA or NHL rows, and its period scores cover under 1% of
  games, so neither was kept. Its college basketball prices are moneyline-only and patchy after 2021-22, so they were left out.
- Check each dataset's license on its Kaggle page before sharing this repo's data outside personal use.
