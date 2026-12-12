# NBA market blend (`nba-blend-v1`)

*Challenger, NBA. Card rebuilt 2026-12-12.*

## What it does
The NBA ratings model shrunk toward the posted spread.

## Data
The ratings model's fair spread and the morning DraftKings/FanDuel spread.

## Method
Weight fitted walk-forward against closing spreads: about 0.07 in Oct-Dec, 0.03 after; it has fallen every season since 2011.

## Bet rule (model-only track, never bet with money)
Model-only spread pick at 53.4%+ cover probability.

## Test on unseen seasons
Walk-forward, 19,182 games (2011-12 to 2025-26), against closing spreads.
- Log loss: market 0.6931, model alone 0.7182, blend 0.6935
- Blend at 53.4%+ cover: 175-184 (48.7%, ROI -6.9%)

## Live record
- Its bets: 0-0, +0.00 units, 0 pending
- Every game on the board: 13 scored, log loss 0.6971 vs market 0.6996 (skill +0.0024)

## Limits
In the backtest its bets lost (48.7% at 53.4%+); it runs to measure, not because it is expected to win.

## Promotion
A challenger replaces its champion only after 200+ graded live bets with better log loss against the market and better average CLV. A model gets a vote on real picks only after 200+ graded games where siding with it beat the closing line by more than 0.5 points on average and covered 53%+.

## Files
- `experiments/pro_v1.py`
- `experiments/pro_v1_results.md`
- `engine/pro_picks.py`

[All model cards](index.md)
