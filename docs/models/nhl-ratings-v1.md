# NHL ratings model (`nhl-ratings-v1`)

*Champion, NHL. Card rebuilt 2027-01-01.*

## What it does
One goal-margin rating per team plus home advantage, turned into a home-win probability for the moneyline.

## Data
This season's ESPN finals (preseason dropped), starting from last season's ratings (backfilled ESPN results).

## Method
Recency-weighted ridge regression on final goal margins; P(home win) = Phi(margin / sigma), sigma about 2.3 goals.

## Bet rule (model-only track, never bet with money)
Model-only moneyline pick when its probability beats the price's break-even by 3+ points.

## Test on unseen seasons
Walk-forward, 14,015 games (2011-12 to 2022-23), against closing moneylines.
- Log loss: market 0.6689, model alone 0.6735, blend 0.669
- Model 3+ points over break-even: 2240-2844 (44.1%, ROI -2.8%)

## Live record
- Its bets: 6-5, +2.85 units, average CLV -6.91 (11), 0 pending
- Every game on the board: 17 scored, log loss 0.5728 vs market 0.5442 (skill -0.0286)

## Limits
No starting goalies, which the market prices heavily; no back-to-backs.

## Promotion
A challenger replaces its champion only after 200+ graded live bets with better log loss against the market and better average CLV. A model gets a vote on real picks only after 200+ graded games where siding with it beat the closing line by more than 0.5 points on average and covered 53%+.

## Files
- `sports/pro/`
- `sports/nhl/`
- `engine/pro_models.py`
- `engine/pro_picks.py`

[All model cards](index.md)
