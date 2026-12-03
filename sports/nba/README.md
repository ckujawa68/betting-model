# NBA model (live as a practice track since Dec 3, 2026)

`nba-ratings-v1` (champion) and `nba-blend-v1` (market-blended challenger), shared code in `sports/pro/`.

- Ratings: one number per team plus home advantage from final margins, recent games weighted more, last
  season's ratings as the starting point (`sports/pro/ratings.py`, settings in `sports/pro/params.json`).
- Spreads: fair home spread = minus the predicted margin; cover chance with sigma about 12.9 points.
- Nightly refit: `engine/pro_models.py` -> `fair_lines_latest.json`, `ratings_latest.json`, `status.json` here.
- Morning picks: `engine/pro_picks.py` -> `data/model_picks/`, board in `data/model_board/pro/`.
- Backtest: `experiments/pro_v1_results.md`. Neither model beats the closing line; the blend roughly ties it.

Earns a vote on real picks only after 200+ graded games where siding with it beats the closing line.
Ideas not built yet: rest and back-to-backs, injuries from the scouting inbox.
