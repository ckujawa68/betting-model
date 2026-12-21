# College basketball ratings model (`cbb-ratings-v1`)

*Champion, CBB. Card rebuilt 2026-12-21.*

## What it does
Adjusted offensive and defensive efficiency and tempo for every Division I team (KenPom-style), turned into a fair spread and total for each game.

## Data
Box scores from sportsdataverse hoopR-mbb-data (this season and last), refit nightly at 3:47 AM Central.

## Method
Weighted ridge regression on points per 100 possessions with home-court advantage, recency weights (half-life 60 days) and last season's ratings, regressed toward average, as the starting point (`sports/cbb/cbbmodel.py`).

## Bet rule (model-only track, never bet with money)
Model-only pick when the posted spread and the fair spread differ by 3+ points.

## Test on unseen seasons
Walk-forward, 24,509 games (2018-19 to 2023-24), against closing spreads.
- Log loss: market 0.6931, model alone 0.7331, blend 0.693 (lower is better; a coin flip is 0.6931)
- Model edges of 3+ points: 4175-4049 (50.8%, ROI -3.1% at -110)

## Live record
- Its bets: 126-132, -17.99 units, average CLV +0.41 (258), 13 pending
- Every game on the board: 399 scored, log loss 0.7254 vs market 0.6937 (skill -0.0317)

## Limits
No injuries, lineups or travel. Its edges are badly overconfident: in the walk-forward test a 10+ point edge claimed 87% and covered 54%.

## Promotion
A challenger replaces its champion only after 200+ graded live bets with better log loss against the market and better average CLV. A model gets a vote on real picks only after 200+ graded games where siding with it beat the closing line by more than 0.5 points on average and covered 53%+.

## Files
- `sports/cbb/`
- `engine/cbb_model.py`
- `engine/model_picks.py`

[All model cards](index.md)
