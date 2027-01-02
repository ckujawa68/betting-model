# NBA ratings model (`nba-ratings-v1`)

*Champion, NBA. Card rebuilt 2027-01-02.*

## What it does
One margin rating per team plus home advantage, turned into a fair spread and a cover probability.

## Data
This season's ESPN finals (preseason dropped), starting from last season's ratings (history file).

## Method
Recency-weighted ridge regression on final margins (`sports/pro/ratings.py`); settings tuned on 2008-09 to 2010-11 (`sports/pro/params.json`).

## Bet rule (model-only track, never bet with money)
Model-only spread pick when posted and fair spreads differ by 3+ points.

## Test on unseen seasons
Walk-forward, 19,182 games (2011-12 to 2025-26), against closing spreads.
- Log loss: market 0.6931, model alone 0.7182, blend 0.6935
- Model edges of 3+ points: 3173-3246 (49.4%, ROI -5.6%)

## Live record
- Its bets: 3-11, -8.28 units, average CLV +0.14 (14), 0 pending
- Every game on the board: 31 scored, log loss 0.759 vs market 0.6979 (skill -0.0611)

## Limits
No rest, back-to-backs, travel or injuries, which is most of what moves NBA lines. Overconfident: its '60-70%' sides covered 49.5%.

## Promotion
A challenger replaces its champion only after 200+ graded live bets with better log loss against the market and better average CLV. A model gets a vote on real picks only after 200+ graded games where siding with it beat the closing line by more than 0.5 points on average and covered 53%+.

## Files
- `sports/pro/`
- `sports/nba/`
- `engine/pro_models.py`
- `engine/pro_picks.py`

[All model cards](index.md)
