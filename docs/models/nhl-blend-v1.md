# NHL market blend (`nhl-blend-v1`)

*Challenger, NHL. Card rebuilt 2026-12-09.*

## What it does
The NHL model's probability blended with the market's no-vig probability in log-odds.

## Data
The ratings model's home-win probability and the morning moneylines.

## Method
Weight chosen by log loss on earlier seasons: about 0.23 in Oct-Dec, 0.03 after.

## Bet rule (model-only track, never bet with money)
Model-only moneyline pick when it beats the break-even by 1+ point.

## Test on unseen seasons
Walk-forward, 14,015 games (2011-12 to 2022-23), against closing moneylines.
- Log loss: market 0.6689, model alone 0.6735, blend 0.669
- Blend 1+ point over break-even: 296-409 (42.0%, ROI -5.6%)

## Live record
- Its bets: 0-0, +0.00 units, 0 pending
- Every game on the board: 17 scored, log loss 0.5497 vs market 0.5442 (skill -0.0055)

## Limits
Ties the closing line in the backtest; the small positive results at bigger edges are within luck.

## Promotion
A challenger replaces its champion only after 200+ graded live bets with better log loss against the market and better average CLV. A model gets a vote on real picks only after 200+ graded games where siding with it beat the closing line by more than 0.5 points on average and covered 53%+.

## Files
- `experiments/pro_v1.py`
- `experiments/pro_v1_results.md`
- `engine/pro_picks.py`

[All model cards](index.md)
